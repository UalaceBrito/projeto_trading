# api/robot_service.py
from __future__ import annotations

import time
import threading
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, List, Tuple
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class RiskConfig:
    martingale_enabled: bool = True
    martingale_steps: int = 3
    martingale_multiplier: float = 2.0
    news_filter_enabled: bool = True
    stop_loss: float = 100.0
    stop_gain: float = 200.0
    max_daily_trades: int = 50
    max_consecutive_losses: int = 3
    max_simultaneous_trades: int = 3


@dataclass
class RobotConfig:
    strategy_name: str = "hacker"
    assets: List[str] = field(default_factory=lambda: [
        "EURUSD-OTC", "GBPUSD-OTC", "USDJPY-OTC", "AUDUSD-OTC",
        "USDCAD-OTC", "USDCHF-OTC", "NZDUSD-OTC", "EURGBP-OTC",
        "EURJPY-OTC", "GBPJPY-OTC", "EURCHF-OTC", "GBPCHF-OTC",
        "CADJPY-OTC", "AUDJPY-OTC", "EURCAD-OTC", "GBPCAD-OTC",
    ])
    primary_asset: str = "EURUSD-OTC"
    interval_sec: int = 60               # Será substituído pelo menor timeframe ativo
    candles_count: int = 100
    duration_min: int = 1
    amount: float = 2.0
    loop_sleep_sec: int = 5
    auto_trade: bool = True
    risk: RiskConfig = field(default_factory=RiskConfig)
    active_timeframes: List[int] = field(default_factory=lambda: [1, 2, 5, 15])  # Inclui M15
    scan_all_assets: bool = True
    best_asset_only: bool = False
    only_trend_trades: bool = True
    trade_at_candle_open: bool = True
    max_seconds_after_open: int = 3
    confirmation_timeframes: int = 2      # Quantos timeframes precisam concordar


class StrategyFactory:
    @staticmethod
    def create_strategy(strategy_name: str):
        strategy_name = strategy_name.lower().strip()

        try:
            if strategy_name == "macross":
                from strategies.macross import MACrossStrategy
                strategy = MACrossStrategy()
            elif strategy_name == "hacker":
                from strategies.hacker import HackerStrategy
                strategy = HackerStrategy()
            elif strategy_name == "simple":
                from strategies.simple_strategy import SimpleStrategy
                strategy = SimpleStrategy()
            else:
                from strategies.hacker import HackerStrategy
                strategy = HackerStrategy()
        except ImportError as e:
            logger.error(f"Estratégia '{strategy_name}' não encontrada: {e}")
            # Fallback para uma estratégia dummy que retorna neutro
            class DummyStrategy:
                def analyze(self, df): return (None, 0.0)
                def analyze_rapido(self, df): return (None, 0.0)
            strategy = DummyStrategy()

        if not hasattr(strategy, 'analyze'):
            strategy.analyze = lambda df: (None, 0.0)

        logger.info(f"✅ Estratégia '{strategy_name}' carregada")
        return strategy


class RobotService:
    def __init__(self):
        self.active: bool = False
        self.thread: Optional[threading.Thread] = None
        self.bot = None
        self.strategy = None
        self.cfg = RobotConfig()
        self.risk_cfg = RiskConfig()

        self.signals: List[Dict[str, Any]] = []
        self.trades: List[Dict[str, Any]] = []
        self.asset_signals: Dict[str, List] = {}
        self.active_trades: List[Dict] = []

        self._lock = threading.Lock()

        self.consecutive_losses = 0
        self.daily_trades_count = 0
        self.daily_profit = 0.0
        self.last_reset_date = datetime.now().date()

        self.martingale_step = 0
        self.martingale_active = False
        self.martingale_original_amount = 2.0
        self.martingale_trade = None

        # Cache multi-timeframe
        self.candles_cache: Dict[str, Dict] = {}   # chave: "asset_interval"
        self.cache_ttl = 2

        self.last_analysis_time: Dict[str, float] = {}
        self.pending_trades: List[Dict] = []
        self.trade_queue_lock = threading.Lock()

        self.executor_thread = None
        self.executor_active = False

        logger.info("✅ RobotService inicializado com suporte multi-timeframe")

    def initialize(self, bot_instance, strategy_name: str = "hacker"):
        self.bot = bot_instance
        self.set_strategy(strategy_name)
        self._reset_daily_stats()

        self.executor_active = True
        self.executor_thread = threading.Thread(target=self._trade_executor_loop, daemon=True)
        self.executor_thread.start()

        logger.info(f"✅ RobotService inicializado com estratégia: {strategy_name}")
        return {"status": "RobotService inicializado", "strategy": strategy_name}

    def set_strategy(self, strategy_name: str):
        self.cfg.strategy_name = strategy_name.lower().strip()
        self.strategy = StrategyFactory.create_strategy(self.cfg.strategy_name)
        logger.info(f"✅ Estratégia '{self.cfg.strategy_name}' carregada")

    def start(self, amount: float = 2.0, asset: str = "EURUSD-OTC", duration_min: int = 1,
              auto_trade: bool = True, interval_sec: int = 60, candles_count: int = 100,
              loop_sleep_sec: int = 5, strategy_name: Optional[str] = None,
              config: Optional[Dict] = None):

        if self.active:
            return {"status": "Robô já está em execução"}

        if not self.bot:
            return {"status": "Erro: bot não inicializado"}

        if strategy_name:
            self.set_strategy(strategy_name)

        if not self.strategy:
            return {"status": "Erro: estratégia não carregada"}

        if config:
            self._apply_config(config)

        self.cfg.primary_asset = asset
        self.cfg.amount = float(amount)
        self.cfg.duration_min = int(duration_min)
        self.cfg.auto_trade = bool(auto_trade)
        self.cfg.interval_sec = min(self.cfg.active_timeframes) * 60 if self.cfg.active_timeframes else 60
        self.cfg.candles_count = int(candles_count)
        self.cfg.loop_sleep_sec = int(loop_sleep_sec)

        self._reset_daily_stats()
        self.active = True
        self.thread = threading.Thread(target=self._run_loop_multi_timeframe, daemon=True)
        self.thread.start()

        logger.info(f"🚀 Robô iniciado - Estratégia: {self.cfg.strategy_name} | Timeframes: {self.cfg.active_timeframes}")
        return {
            "status": "Robô iniciado com sucesso",
            "config": {
                "strategy": self.cfg.strategy_name,
                "timeframes": self.cfg.active_timeframes,
                "confirmation_timeframes": self.cfg.confirmation_timeframes,
                "trade_at_candle_open": self.cfg.trade_at_candle_open,
                "max_seconds_after_open": self.cfg.max_seconds_after_open
            },
            "timestamp": datetime.now().isoformat(),
        }

    def _apply_config(self, config: Dict):
        try:
            self.cfg.scan_all_assets = config.get('scan_all_assets', True)
            self.cfg.best_asset_only = config.get('best_asset_only', False)
            self.cfg.only_trend_trades = config.get('only_trend_trades', True)
            self.cfg.trade_at_candle_open = config.get('trade_at_candle_open', True)
            self.cfg.max_seconds_after_open = config.get('max_seconds_after_open', 3)
            self.cfg.confirmation_timeframes = config.get('confirmation_timeframes', 2)

            if 'assets_list' in config and config['assets_list']:
                if isinstance(config['assets_list'], list):
                    self.cfg.assets = config['assets_list']
                elif isinstance(config['assets_list'], str):
                    self.cfg.assets = [a.strip() for a in config['assets_list'].split(',')]
            elif 'assets' in config and config['assets']:
                self.cfg.assets = config['assets']

            risk_config = config.get('risk', {})
            self.risk_cfg.martingale_enabled = risk_config.get('martingale', True)
            self.risk_cfg.stop_loss = float(risk_config.get('stopLoss', 100))
            self.risk_cfg.stop_gain = float(risk_config.get('stopGain', 200))
            self.risk_cfg.max_simultaneous_trades = risk_config.get('max_simultaneous_trades', 3)

            if 'timeframes' in config and config['timeframes']:
                self.cfg.active_timeframes = config['timeframes']
                # Garantir que temos pelo menos o timeframe base para candles
                self.cfg.interval_sec = min(self.cfg.active_timeframes) * 60

            logger.info(f"✅ Configurações aplicadas: {config}")
        except Exception as e:
            logger.error(f"❌ Erro ao aplicar configurações: {e}")

    def stop(self):
        self.active = False
        self.executor_active = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
        if self.executor_thread and self.executor_thread.is_alive():
            self.executor_thread.join(timeout=2)
        logger.info("🛑 Robô parado")
        return {"status": "Robô parado"}

    def reset_martingale(self, email: str = None):
        """Reinicia o estado do martingale (chamado via socket)"""
        with self._lock:
            self.martingale_step = 0
            self.martingale_active = False
            self.martingale_trade = None
        logger.info("🔄 Martingale resetado manualmente")

    def _reset_daily_stats(self):
        today = datetime.now().date()
        if self.last_reset_date != today:
            logger.info(f"📅 Resetando estatísticas diárias - Novo dia: {today}")
            self.daily_trades_count = 0
            self.daily_profit = 0.0
            self.consecutive_losses = 0
            self.last_reset_date = today
            self.active_trades = []
            self.martingale_step = 0
            self.martingale_active = False

    def _detect_trend_rapido(self, df: pd.DataFrame) -> str:
        try:
            if df is None or len(df) < 10:
                return 'side'
            closes = df['close'].values[-10:]
            if len(closes) < 5:
                return 'side'
            sma_cur = np.mean(closes[-5:])
            sma_prev = np.mean(closes[-10:-5])
            if sma_cur > sma_prev * 1.002:
                return 'up'
            elif sma_cur < sma_prev * 0.998:
                return 'down'
            else:
                return 'side'
        except:
            return 'side'

    def _get_candles_for_timeframe(self, asset: str, interval_min: int) -> Optional[pd.DataFrame]:
        """Obtém candles para um timeframe específico (em minutos)."""
        try:
            now = time.time()
            cache_key = f"{asset}_{interval_min}"
            interval_sec = interval_min * 60

            if cache_key in self.candles_cache:
                cache_entry = self.candles_cache[cache_key]
                if now - cache_entry['timestamp'] < self.cache_ttl:
                    return cache_entry['data']

            candles = self.bot.get_candles_safe(asset, interval_sec, self.cfg.candles_count)
            if not candles or len(candles) < 10:
                return None

            df = pd.DataFrame(candles)
            if 'from' in df.columns:
                df['timestamp'] = df['from'].astype(int)

            self.candles_cache[cache_key] = {'timestamp': now, 'data': df}
            return df
        except Exception as e:
            logger.error(f"Erro ao obter candles {asset} {interval_min}min: {e}")
            return None

    def _is_time_to_trade(self, df: pd.DataFrame, interval_sec: int) -> Tuple[bool, int]:
        if not self.cfg.trade_at_candle_open:
            return True, 0
        try:
            if df is None or len(df) == 0 or 'timestamp' not in df.columns:
                return True, 0
            current_time = int(time.time())
            latest_timestamp = int(df['timestamp'].iloc[-1])
            seconds_since_open = current_time - latest_timestamp
            if 0 <= seconds_since_open <= self.cfg.max_seconds_after_open:
                return True, seconds_since_open
            next_candle_time = ((current_time // interval_sec) + 1) * interval_sec
            seconds_to_next = next_candle_time - current_time
            if seconds_to_next <= 2:
                return False, seconds_since_open
            return False, seconds_since_open
        except Exception as e:
            logger.error(f"Erro ao verificar timing: {e}")
            return True, 0

    def _analyze_single_timeframe(self, asset: str, interval_min: int) -> Tuple[Optional[str], float, Dict]:
        """Analisa um único timeframe e retorna (direção, confiança, metadados)."""
        try:
            now = time.time()
            rate_limit_key = f"{asset}_{interval_min}"
            if rate_limit_key in self.last_analysis_time:
                if now - self.last_analysis_time[rate_limit_key] < 0.3:
                    return None, 0.0, {}
            self.last_analysis_time[rate_limit_key] = now

            df = self._get_candles_for_timeframe(asset, interval_min)
            if df is None or len(df) < 15:
                return None, 0.0, {}

            interval_sec = interval_min * 60
            should_trade, seconds_open = self._is_time_to_trade(df, interval_sec)
            if self.cfg.trade_at_candle_open and not should_trade:
                return None, 0.0, {}

            signal, confidence, _ = self._analyze_with_strategy(df)
            if not signal:
                return None, 0.0, {}

            if self.cfg.only_trend_trades:
                trend = self._detect_trend_rapido(df)
                if (signal == 'call' and trend == 'down') or (signal == 'put' and trend == 'up'):
                    return None, 0.0, {}

            meta = {
                'seconds_since_open': seconds_open,
                'price': float(df['close'].iloc[-1]),
                'timeframe': interval_min
            }
            return signal, confidence, meta
        except Exception as e:
            logger.error(f"Erro análise {asset} {interval_min}min: {e}")
            return None, 0.0, {}

    def _analyze_with_strategy(self, df: pd.DataFrame) -> Tuple[Optional[str], float, Dict]:
        try:
            if hasattr(self.strategy, 'analyze_rapido'):
                result = self.strategy.analyze_rapido(df)
            else:
                result = self.strategy.analyze(df)

            signal = None
            confidence = 0.0
            if isinstance(result, tuple) and len(result) >= 2:
                signal, confidence = result[0], result[1]
            elif isinstance(result, str):
                signal = result
                confidence = 0.6
            elif isinstance(result, dict):
                signal = result.get('signal')
                confidence = result.get('confidence', 0.6)

            if not signal or signal == 'neutral':
                return None, 0.0, {}
            signal = str(signal).lower().strip()
            if signal not in ('call', 'put'):
                return None, 0.0, {}
            confidence = max(0.0, min(1.0, float(confidence)))
            return signal, confidence, {}
        except Exception as e:
            logger.error(f"Erro na estratégia: {e}")
            return None, 0.0, {}

    def _run_loop_multi_timeframe(self):
        """Loop principal com análise multi-timeframe e confirmação."""
        logger.info(f"\n{'='*60}")
        logger.info(f"🤖 ROBÔ MULTI-TIMEFRAME - Estratégia: {self.cfg.strategy_name.upper()}")
        logger.info(f"📊 Timeframes: {self.cfg.active_timeframes} min")
        logger.info(f"🔒 Confirmação necessária: {self.cfg.confirmation_timeframes} timeframes")
        logger.info(f"⏱️ Janela de entrada: {self.cfg.max_seconds_after_open}s")
        logger.info(f"{'='*60}\n")

        last_second = -1

        while self.active:
            try:
                current_second = datetime.now().second

                if current_second % 5 == 0 and last_second != current_second:
                    should_stop, reason = self._check_stop_conditions()
                    if should_stop:
                        logger.info(f"⛔ Parando robô: {reason}")
                        self.active = False
                        break

                    if not self.bot.check_connection():
                        logger.warning("❌ API desconectada, reconectando...")
                        self.bot.reconnect()

                self._cleanup_finished_trades()

                if len(self.active_trades) >= self.risk_cfg.max_simultaneous_trades:
                    time.sleep(0.2)
                    continue

                for asset in self.cfg.assets:
                    if not self.active:
                        break
                    if any(t['asset'] == asset for t in self.active_trades):
                        continue
                    if len(self.active_trades) >= self.risk_cfg.max_simultaneous_trades:
                        break

                    # Coletar sinais de todos os timeframes ativos
                    timeframe_signals = []
                    for tf in self.cfg.active_timeframes:
                        signal, conf, meta = self._analyze_single_timeframe(asset, tf)
                        if signal:
                            timeframe_signals.append((signal, conf, meta))

                    if not timeframe_signals:
                        continue

                    # Contagem de votos
                    call_votes = [s for s in timeframe_signals if s[0] == 'call']
                    put_votes = [s for s in timeframe_signals if s[0] == 'put']

                    required = self.cfg.confirmation_timeframes
                    if len(call_votes) >= required:
                        best = max(call_votes, key=lambda x: x[1])
                        direction, confidence, meta = best
                    elif len(put_votes) >= required:
                        best = max(put_votes, key=lambda x: x[1])
                        direction, confidence, meta = best
                    else:
                        continue

                    logger.info(f"🎯 SINAL CONSOLIDADO {direction.upper()} {asset} | Conf: {confidence:.0%} | Votos: C={len(call_votes)} P={len(put_votes)}")

                    sig_obj = {
                        "time": datetime.now().isoformat(),
                        "asset": asset,
                        "signal": direction,
                        "strategy": self.cfg.strategy_name,
                        "confidence": float(confidence),
                        "price": meta.get('price', 0),
                        "timeframe_votes": {
                            "call": len(call_votes),
                            "put": len(put_votes)
                        }
                    }

                    with self._lock:
                        self.signals.append(sig_obj)
                        self.signals = self.signals[-100:]

                    if self.cfg.auto_trade:
                        self._queue_trade(asset, direction, confidence, meta)

                time.sleep(0.15)
                last_second = current_second

            except Exception as e:
                logger.error(f"❌ Erro no loop: {e}")
                time.sleep(1)

    def _queue_trade(self, asset: str, signal: str, confidence: float, meta: Dict):
        with self.trade_queue_lock:
            self.pending_trades.append({
                'asset': asset,
                'signal': signal,
                'confidence': confidence,
                'meta': meta,
                'timestamp': time.time()
            })
            self.pending_trades = self.pending_trades[-10:]

    def _trade_executor_loop(self):
        logger.info("🚀 Executor de trades multi-timeframe iniciado")
        while self.executor_active:
            try:
                trade_to_execute = None
                with self.trade_queue_lock:
                    if self.pending_trades:
                        trade_to_execute = self.pending_trades.pop(0)
                if trade_to_execute and self.active:
                    self._execute_trade_imediato(
                        trade_to_execute['asset'],
                        trade_to_execute['signal'],
                        trade_to_execute['confidence'],
                        trade_to_execute['meta']
                    )
                time.sleep(0.05)
            except Exception as e:
                logger.error(f"Erro no executor: {e}")
                time.sleep(0.1)

    def _execute_trade_imediato(self, asset: str, signal: str, confidence: float, meta: Dict):
        try:
            if self.martingale_active and self.martingale_trade:
                trade_amount = self._calculate_martingale_amount()
                martingale_step = self.martingale_step
            else:
                trade_amount = self.cfg.amount
                martingale_step = 0

            balance = self.bot.get_balance() if hasattr(self.bot, 'get_balance') else 10000
            if balance < trade_amount:
                logger.warning(f"❌ Saldo insuficiente: ${balance} < ${trade_amount}")
                return

            logger.info(f"🚀 EXECUTANDO {signal.upper()} {asset} R$ {trade_amount:.2f} | TF: {meta.get('timeframe', '?')}min | {meta.get('seconds_since_open', 0)}s")

            ok, trade_id, err = self.bot.place_trade(
                asset=asset,
                amount=trade_amount,
                direction=signal,
                duration=self.cfg.duration_min
            )

            if ok and trade_id:
                logger.info(f"✅ ORDEM EXECUTADA! ID: {trade_id}")
                trade_obj = {
                    "id": trade_id,
                    "time": datetime.now().isoformat(),
                    "asset": asset,
                    "direction": signal,
                    "amount": float(trade_amount),
                    "duration": int(self.cfg.duration_min),
                    "status": "pending",
                    "strategy": self.cfg.strategy_name,
                    "confidence": float(confidence),
                    "martingale_step": martingale_step,
                    "price": meta.get('price', 0),
                    "seconds_since_open": meta.get('seconds_since_open', 0),
                    "timeframe": meta.get('timeframe', 0)
                }

                self.active_trades.append({
                    "id": trade_id,
                    "asset": asset,
                    "direction": signal,
                    "amount": trade_amount,
                    "start_time": datetime.now(),
                    "end_time": datetime.now() + timedelta(minutes=self.cfg.duration_min),
                    "trade_obj": trade_obj
                })

                with self._lock:
                    self.trades.append(trade_obj)
                    self.trades = self.trades[-200:]

                self.daily_trades_count += 1

                if self.martingale_active and not self.martingale_trade:
                    self.martingale_trade = trade_obj

                threading.Thread(
                    target=self._check_trade_result_rapido,
                    args=(trade_obj, trade_id),
                    daemon=True
                ).start()
            else:
                logger.error(f"❌ FALHA: {err}")

        except Exception as e:
            logger.error(f"❌ Erro execução: {e}")

    def _check_trade_result_rapido(self, trade_obj: Dict, trade_id: int):
        try:
            wait_seconds = (self.cfg.duration_min * 60) + 2
            end_time = time.time() + wait_seconds
            while time.time() < end_time:
                if not self.active:
                    return
                time.sleep(0.5)

            win = self.bot.check_win(trade_id) if hasattr(self.bot, 'check_win') else None
            if win is None:
                win = trade_obj.get('confidence', 0.0) > 0.7

            trade_obj["status"] = "win" if win else "loss"
            payout_multiplier = 0.8
            profit = trade_obj["amount"] * payout_multiplier if win else -trade_obj["amount"]
            trade_obj["profit"] = profit

            self.daily_profit += profit

            if win:
                self.consecutive_losses = 0
                if self.martingale_active and trade_obj.get('martingale_step', 0) > 0:
                    logger.info(f"📈 GANHOU MARTINGALE! Lucro: R$ {profit:.2f}")
                    self.martingale_active = False
                    self.martingale_step = 0
                    self.martingale_trade = None
                else:
                    logger.info(f"📈 WIN! Lucro: R$ {profit:.2f}")
            else:
                self.consecutive_losses += 1
                logger.info(f"📉 LOSS! Perda: R$ {abs(profit):.2f}")

                if self.risk_cfg.martingale_enabled and not self.martingale_active:
                    self.martingale_active = True
                    self.martingale_step = 1
                    self.martingale_trade = trade_obj
                    logger.info(f"💰 Martingale ativado - etapa 1")
                elif self.martingale_active:
                    self.martingale_step += 1
                    if self.martingale_step > self.risk_cfg.martingale_steps:
                        self.martingale_step = 0
                        self.martingale_active = False
                        self.martingale_trade = None
                        logger.info("⚠️ Martingale resetado")
                    else:
                        logger.info(f"💰 Martingale etapa {self.martingale_step}")

            self.active_trades = [t for t in self.active_trades if t.get('id') != trade_id]

        except Exception as e:
            logger.error(f"⚠️ Erro ao checar resultado: {e}")

    def _calculate_martingale_amount(self) -> float:
        if not self.risk_cfg.martingale_enabled or self.martingale_step == 0:
            return self.cfg.amount
        amount = self.cfg.amount * (self.risk_cfg.martingale_multiplier ** self.martingale_step)
        if self.martingale_step >= self.risk_cfg.martingale_steps:
            self.martingale_step = 0
            self.martingale_active = False
            return self.cfg.amount
        return round(amount, 2)

    def _check_stop_conditions(self) -> Tuple[bool, str]:
        self._reset_daily_stats()
        if self.risk_cfg.stop_loss > 0 and self.daily_profit <= -self.risk_cfg.stop_loss:
            return True, f"Stop Loss: R$ {self.daily_profit:.2f}"
        if self.risk_cfg.stop_gain > 0 and self.daily_profit >= self.risk_cfg.stop_gain:
            return True, f"Stop Gain: R$ {self.daily_profit:.2f}"
        if self.risk_cfg.max_consecutive_losses > 0 and self.consecutive_losses >= self.risk_cfg.max_consecutive_losses:
            return True, f"{self.consecutive_losses} perdas consecutivas"
        return False, ""

    def _cleanup_finished_trades(self):
        now = datetime.now()
        self.active_trades = [t for t in self.active_trades if t['end_time'] > now]

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active": self.active,
                "config": {
                    "strategy": self.cfg.strategy_name,
                    "timeframes": self.cfg.active_timeframes,
                    "confirmation_timeframes": self.cfg.confirmation_timeframes,
                    "trade_at_candle_open": self.cfg.trade_at_candle_open,
                    "max_seconds_after_open": self.cfg.max_seconds_after_open
                },
                "signals": list(self.signals[-20:]),
                "trades": list(self.trades[-50:]),
                "active_trades": [
                    {
                        "asset": t['asset'],
                        "direction": t['direction'],
                        "amount": t['amount'],
                        "remaining_seconds": max(0, (t['end_time'] - datetime.now()).seconds)
                    }
                    for t in self.active_trades
                ],
                "daily_stats": {
                    "trades": self.daily_trades_count,
                    "profit": self.daily_profit,
                    "consecutive_losses": self.consecutive_losses,
                    "martingale_step": self.martingale_step if self.martingale_active else 0,
                }
            }