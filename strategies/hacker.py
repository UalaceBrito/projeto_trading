"""
Estratégia Hacker - Versão OTIMIZADA para velocidade
"""
import pandas as pd
import numpy as np
from typing import Optional, Tuple, Dict
from dataclasses import dataclass

@dataclass
class HackerConfig:
    rsi_period: int = 14
    rsi_oversold: int = 30
    rsi_overbought: int = 70
    ema_fast: int = 9
    ema_slow: int = 21
    min_confidence: float = 0.6

class HackerStrategy:
    """Estratégia Hacker OTIMIZADA para velocidade"""
    
    def __init__(self, config: HackerConfig = None):
        self.config = config or HackerConfig()
        self.name = "HACKER"
        self.version = "2.0.0"
    
    def analyze(self, df: pd.DataFrame) -> Tuple[Optional[str], float]:
        """Análise padrão"""
        return self.analyze_rapido(df)
    
    def analyze_rapido(self, df: pd.DataFrame) -> Tuple[Optional[str], float]:
        """Análise OTIMIZADA para velocidade"""
        try:
            if df is None or len(df) < 30:
                return None, 0.0
            
            # Extrair arrays numpy para cálculos rápidos
            closes = df['close'].values
            highs = df['high'].values
            lows = df['low'].values
            
            # Calcular apenas o necessário
            rsi = self._calc_rsi_rapido(closes)
            ema_fast = self._calc_ema_rapido(closes, self.config.ema_fast)
            ema_slow = self._calc_ema_rapido(closes, self.config.ema_slow)
            
            # Últimos valores
            current_close = closes[-1]
            current_rsi = rsi[-1] if rsi is not None else 50
            current_ema_fast = ema_fast[-1] if ema_fast is not None else current_close
            current_ema_slow = ema_slow[-1] if ema_slow is not None else current_close
            
            # Sistema de pontuação simplificado
            buy_score = 0
            sell_score = 0
            
            # RSI
            if current_rsi < 35:  # Oversold
                buy_score += 2
            elif current_rsi > 65:  # Overbought
                sell_score += 2
            
            # EMA
            if current_ema_fast > current_ema_slow and current_close > current_ema_fast:
                buy_score += 2
            elif current_ema_fast < current_ema_slow and current_close < current_ema_fast:
                sell_score += 2
            
            # Tendência rápida (últimos 3 candles)
            if len(closes) >= 3:
                if closes[-1] > closes[-2] > closes[-3]:
                    buy_score += 1
                elif closes[-1] < closes[-2] < closes[-3]:
                    sell_score += 1
            
            # Decisão
            if buy_score > sell_score:
                confidence = min(buy_score / 5, 0.95)
                if confidence >= self.config.min_confidence:
                    return 'call', confidence
            elif sell_score > buy_score:
                confidence = min(sell_score / 5, 0.95)
                if confidence >= self.config.min_confidence:
                    return 'put', confidence
            
            return None, 0.0
            
        except Exception as e:
            return None, 0.0
    
    def _calc_rsi_rapido(self, prices, period=14):
        """RSI otimizado"""
        try:
            deltas = np.diff(prices)
            seed = deltas[:period+1]
            up = seed[seed >= 0].sum() / period
            down = -seed[seed < 0].sum() / period
            rs = up / down if down != 0 else 100
            rsi = np.zeros_like(prices)
            rsi[:period] = 100 - 100 / (1 + rs)
            
            for i in range(period, len(prices)):
                delta = deltas[i-1]
                if delta > 0:
                    upval = delta
                    downval = 0
                else:
                    upval = 0
                    downval = -delta
                
                up = (up * (period - 1) + upval) / period
                down = (down * (period - 1) + downval) / period
                rs = up / down if down != 0 else 100
                rsi[i] = 100 - 100 / (1 + rs)
            
            return rsi
        except:
            return None
    
    def _calc_ema_rapido(self, prices, period):
        """EMA otimizado"""
        try:
            if len(prices) < period:
                return None
                
            multiplier = 2 / (period + 1)
            ema = np.zeros_like(prices)
            ema[:period] = np.mean(prices[:period])
            
            for i in range(period, len(prices)):
                ema[i] = (prices[i] - ema[i-1]) * multiplier + ema[i-1]
            
            return ema
        except:
            return None