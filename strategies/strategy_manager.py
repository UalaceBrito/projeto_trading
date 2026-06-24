"""
Gerenciador de estratégias de trading
"""
from typing import Dict, List, Optional, Any, Type
import pandas as pd
import numpy as np
from threading import Lock
from datetime import datetime

from core.logger import get_logger
from strategies.base_strategy import BaseStrategy, Signal
from strategies.macross import MACrossStrategy
from strategies.hacker import HackerStrategy
from strategies.simple_strategy import SimpleStrategy

class StrategyManager:
    """Gerenciador central de estratégias"""
    
    def __init__(self):
        self.logger = get_logger(__name__)
        
        # Registro de estratégias disponíveis (todas herdam de BaseStrategy)
        self._available_strategies = {
            'macross': MACrossStrategy,
            'hacker': HackerStrategy,
            'simple': SimpleStrategy
        }
        
        # Estratégias carregadas
        self._strategies: Dict[str, BaseStrategy] = {}
        
        # Cache de sinais
        self._signal_cache: Dict[str, List[Signal]] = {}
        
        # Lock para thread safety
        self._lock = Lock()
        
        self.logger.info("StrategyManager inicializado")
    
    def load_strategy(self, name: str, params: Optional[Dict] = None) -> bool:
        """
        Carrega uma estratégia pelo nome
        
        Args:
            name: Nome da estratégia
            params: Parâmetros para configurar a estratégia
            
        Returns:
            True se carregada com sucesso, False caso contrário
        """
        with self._lock:
            if name not in self._available_strategies:
                self.logger.error(f"Estratégia não encontrada: {name}")
                return False
            
            try:
                # Instancia estratégia
                strategy_class = self._available_strategies[name]
                strategy = strategy_class()
                
                # Configura parâmetros
                if params:
                    strategy.set_parameters(params)
                
                # Registra estratégia
                self._strategies[name] = strategy
                
                self.logger.info(f"Estratégia carregada: {strategy}")
                return True
                
            except Exception as e:
                self.logger.error(f"Erro ao carregar estratégia {name}: {e}")
                return False
    
    def unload_strategy(self, name: str) -> bool:
        """
        Descarrega uma estratégia
        
        Args:
            name: Nome da estratégia
            
        Returns:
            True se descarregada com sucesso
        """
        with self._lock:
            if name in self._strategies:
                del self._strategies[name]
                self.logger.info(f"Estratégia descarregada: {name}")
                return True
            
            return False
    
    def generate_signals(self, df: pd.DataFrame, asset: str) -> List[Signal]:
        """
        Gera sinais de todas as estratégias carregadas
        
        Args:
            df: DataFrame com dados de mercado
            asset: Nome do ativo
            
        Returns:
            Lista de sinais gerados
        """
        signals = []
        
        if df is None or len(df) == 0:
            return signals
        
        with self._lock:
            for name, strategy in self._strategies.items():
                if not strategy.enabled:
                    continue
                
                try:
                    # Valida dados
                    if not strategy.validate_data(df):
                        self.logger.warning(f"Dados inválidos para estratégia {name}")
                        continue
                    
                    # Gera sinal
                    signal = strategy.get_current_signal(df)
                    
                    if signal:
                        # Preenche informações do ativo
                        signal.asset = asset
                        signal.metadata['strategy'] = name
                        signal.metadata['strategy_weight'] = strategy.weight
                        
                        # Aplica peso da estratégia na confiança
                        signal.confidence *= strategy.weight
                        
                        signals.append(signal)
                        
                        # Log do sinal
                        self.logger.debug(f"Sinal gerado: {signal.type} - {asset} - {signal.strength}")
                        
                        # Atualiza cache
                        self._cache_signal(asset, signal)
                        
                except Exception as e:
                    self.logger.error(f"Erro ao gerar sinais com {name}: {e}")
        
        # Combina sinais de múltiplas estratégias
        combined_signals = self._combine_signals(signals)
        
        return combined_signals
    
    def _combine_signals(self, signals: List[Signal]) -> List[Signal]:
        """
        Combina sinais de múltiplas estratégias
        
        Args:
            signals: Lista de sinais individuais
            
        Returns:
            Lista de sinais combinados
        """
        if len(signals) <= 1:
            return signals
        
        # Agrupa por ativo e tipo
        grouped = {}
        
        for signal in signals:
            key = f"{signal.asset}_{signal.type}"
            
            if key not in grouped:
                grouped[key] = {
                    'signals': [],
                    'total_weight': 0,
                    'max_strength': 0
                }
            
            grouped[key]['signals'].append(signal)
            grouped[key]['total_weight'] += signal.metadata.get('strategy_weight', 1)
            grouped[key]['max_strength'] = max(
                grouped[key]['max_strength'],
                self._strength_to_value(signal.strength)
            )
        
        # Cria sinais combinados
        combined = []
        
        for key, group in grouped.items():
            if len(group['signals']) > 1:
                # Calcula confiança média ponderada
                weighted_confidence = sum(
                    s.confidence * s.metadata.get('strategy_weight', 1)
                    for s in group['signals']
                ) / group['total_weight']
                
                # Usa o primeiro sinal como base
                base_signal = group['signals'][0]
                
                combined_signal = Signal(
                    timestamp=base_signal.timestamp,
                    asset=base_signal.asset,
                    type=base_signal.type,
                    strength=self._value_to_strength(group['max_strength']),
                    price=base_signal.price,
                    confidence=weighted_confidence,
                    indicator=f"ENSEMBLE_{len(group['signals'])}",
                    metadata={
                        'combined': True,
                        'strategies': [s.indicator for s in group['signals']],
                        'individual_signals': group['signals']
                    }
                )
                
                combined.append(combined_signal)
            else:
                combined.append(group['signals'][0])
        
        return combined
    
    def _strength_to_value(self, strength: str) -> int:
        """Converte força para valor numérico"""
        mapping = {'WEAK': 1, 'MEDIUM': 2, 'STRONG': 3}
        return mapping.get(strength, 1)
    
    def _value_to_strength(self, value: int) -> str:
        """Converte valor numérico para força"""
        if value >= 3:
            return 'STRONG'
        elif value >= 2:
            return 'MEDIUM'
        else:
            return 'WEAK'
    
    def _cache_signal(self, asset: str, signal: Signal):
        """Armazena sinal em cache"""
        if asset not in self._signal_cache:
            self._signal_cache[asset] = []
        
        self._signal_cache[asset].append(signal)
        
        # Mantém apenas últimos 100 sinais
        if len(self._signal_cache[asset]) > 100:
            self._signal_cache[asset] = self._signal_cache[asset][-100:]
    
    def get_strategy(self, name: str) -> Optional[BaseStrategy]:
        """Obtém uma estratégia carregada"""
        return self._strategies.get(name)
    
    def get_all_strategies(self) -> Dict[str, BaseStrategy]:
        """Obtém todas as estratégias carregadas"""
        return self._strategies.copy()
    
    def get_enabled_strategies(self) -> List[BaseStrategy]:
        """Obtém apenas estratégias habilitadas"""
        return [s for s in self._strategies.values() if s.enabled]
    
    def get_signals(self, asset: Optional[str] = None) -> List[Signal]:
        """Obtém sinais do cache"""
        if asset:
            return self._signal_cache.get(asset, [])
        else:
            all_signals = []
            for signals in self._signal_cache.values():
                all_signals.extend(signals)
            return all_signals
    
    def update_strategy_params(self, name: str, params: Dict) -> bool:
        """Atualiza parâmetros de uma estratégia"""
        strategy = self.get_strategy(name)
        
        if strategy:
            strategy.set_parameters(params)
            self.logger.info(f"Parâmetros atualizados para {name}: {params}")
            return True
        
        return False
    
    def register_strategy(self, name: str, strategy_class: Type[BaseStrategy]):
        """Registra uma nova estratégia"""
        with self._lock:
            self._available_strategies[name] = strategy_class
            self.logger.info(f"Estratégia registrada: {name}")
    
    def reset_metrics(self):
        """Reseta métricas de todas as estratégias"""
        for strategy in self._strategies.values():
            strategy.metrics = {
                'total_signals': 0,
                'winning_signals': 0,
                'losing_signals': 0,
                'accuracy': 0.0,
                'profit_factor': 0.0,
                'avg_return': 0.0
            }
        
        self.logger.info("Métricas resetadas")