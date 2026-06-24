"""
Classe base para todas as estratégias de trading
"""
from abc import ABC, abstractmethod
from typing import Dict, Optional, List, Any
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class Signal:
    """Estrutura de sinal de trading"""
    timestamp: datetime
    asset: str
    type: str  # 'BUY', 'SELL', 'CLOSE'
    strength: str  # 'WEAK', 'MEDIUM', 'STRONG'
    price: float
    confidence: float
    indicator: str
    metadata: Dict[str, Any] = field(default_factory=dict)

class BaseStrategy(ABC):
    """Classe base abstrata para estratégias de trading"""
    
    def __init__(self, name: str = None):
        self.name = name or self.__class__.__name__
        self.short_name = self.name[:10]
        self.version = "1.0.0"
        self.enabled = True
        self.weight = 1.0
        
        # Métricas da estratégia
        self.metrics = {
            'total_signals': 0,
            'winning_signals': 0,
            'losing_signals': 0,
            'accuracy': 0.0,
            'profit_factor': 0.0,
            'avg_return': 0.0
        }
        
        # Cache de indicadores
        self._indicator_cache = {}
        self._cache_ttl = 60  # segundos
    
    @abstractmethod
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Calcula indicadores técnicos para a estratégia
        
        Args:
            df: DataFrame com dados OHLCV
            
        Returns:
            DataFrame com indicadores adicionados
        """
        pass
    
    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Gera sinais de trading baseados nos indicadores
        
        Args:
            df: DataFrame com dados e indicadores
            
        Returns:
            DataFrame com colunas de sinal adicionadas
        """
        pass
    
    def get_current_signal(self, df: pd.DataFrame) -> Optional[Signal]:
        """
        Retorna o sinal atual baseado no último candle
        
        Args:
            df: DataFrame com dados
            
        Returns:
            Dicionário com sinal ou None
        """
        df_with_signals = self.generate_signals(df)
        
        if len(df_with_signals) == 0:
            return None
        
        latest = df_with_signals.iloc[-1]
        
        # Verifica se há sinal
        if 'signal' in latest and latest['signal'] != 0:
            signal_value = latest['signal']
            
            signal_type = 'BUY' if signal_value > 0 else 'SELL'
            
            return Signal(
                timestamp=latest.name if hasattr(latest, 'name') else datetime.now(),
                asset='',  # Será preenchido pelo gerenciador
                type=signal_type,
                strength=self._calculate_strength(latest),
                price=latest.get('close', 0),
                confidence=self._calculate_confidence(latest),
                indicator=self.name,
                metadata=self._extract_metadata(latest)
            )
        
        return None
    
    def _calculate_strength(self, row: pd.Series) -> str:
        """
        Calcula a força do sinal
        
        Args:
            row: Linha do DataFrame com indicadores
            
        Returns:
            'WEAK', 'MEDIUM', ou 'STRONG'
        """
        # Implementação padrão - pode ser sobrescrita
        confidence = 0.0
        
        # Verifica indicadores de força
        if 'confidence' in row:
            confidence = row['confidence']
        elif 'strength' in row:
            confidence = row['strength'] / 100.0
        
        if confidence >= 0.8:
            return 'STRONG'
        elif confidence >= 0.5:
            return 'MEDIUM'
        else:
            return 'WEAK'
    
    def _calculate_confidence(self, row: pd.Series) -> float:
        """
        Calcula o nível de confiança do sinal
        
        Args:
            row: Linha do DataFrame com indicadores
            
        Returns:
            Valor entre 0 e 1
        """
        # Implementação padrão - pode ser sobrescrita
        if 'confidence' in row:
            return min(1.0, max(0.0, float(row['confidence'])))
        
        return 0.5
    
    def _extract_metadata(self, row: pd.Series) -> Dict:
        """
        Extrai metadados relevantes para o sinal
        
        Args:
            row: Linha do DataFrame
            
        Returns:
            Dicionário com metadados
        """
        metadata = {}
        
        # Extrai indicadores relevantes
        indicator_columns = ['sma_fast', 'sma_slow', 'rsi', 'macd', 'signal', 'histogram']
        
        for col in indicator_columns:
            if col in row:
                metadata[col] = row[col]
        
        return metadata
    
    def get_parameters(self) -> Dict:
        """
        Retorna os parâmetros atuais da estratégia
        
        Returns:
            Dicionário com parâmetros
        """
        return {}
    
    def set_parameters(self, params: Dict):
        """
        Define os parâmetros da estratégia
        
        Args:
            params: Dicionário com parâmetros
        """
        pass
    
    def validate_data(self, df: pd.DataFrame) -> bool:
        """
        Valida se o DataFrame contém os dados necessários
        
        Args:
            df: DataFrame a ser validado
            
        Returns:
            True se válido, False caso contrário
        """
        required_columns = ['open', 'high', 'low', 'close']
        
        for col in required_columns:
            if col not in df.columns:
                return False
        
        if len(df) < 2:
            return False
        
        return True
    
    def clear_cache(self):
        """Limpa o cache de indicadores"""
        self._indicator_cache.clear()
    
    def update_metrics(self, trade_result: Dict):
        """
        Atualiza métricas da estratégia com resultado de trade
        
        Args:
            trade_result: Dicionário com resultado do trade
        """
        self.metrics['total_signals'] += 1
        
        if trade_result.get('profit', 0) > 0:
            self.metrics['winning_signals'] += 1
        else:
            self.metrics['losing_signals'] += 1
        
        # Calcula acurácia
        if self.metrics['total_signals'] > 0:
            self.metrics['accuracy'] = (
                self.metrics['winning_signals'] / self.metrics['total_signals']
            )
        
        # Calcula fator de lucro
        if self.metrics['losing_signals'] > 0:
            self.metrics['profit_factor'] = (
                self.metrics['winning_signals'] / self.metrics['losing_signals']
            )
    
    def __repr__(self) -> str:
        """Representação string da estratégia"""
        return f"{self.name} (v{self.version})"