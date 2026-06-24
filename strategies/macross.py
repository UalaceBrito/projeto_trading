"""
Implementação da estratégia MACross - Versão OTIMIZADA
Herda de BaseStrategy para compatibilidade total
"""
import pandas as pd
import numpy as np
from typing import Optional, Tuple
from dataclasses import dataclass
from enum import Enum

from strategies.base_strategy import BaseStrategy


class MaValueType(Enum):
    OPEN = 'open'
    HIGH = 'high'
    LOW = 'low'
    CLOSE = 'close'
    HL2 = 'hl2'
    HLC3 = 'hlc3'
    OHLC4 = 'ohlc4'


@dataclass
class MACrossStrategyConfig:
    ma_fast_period: int = 5
    ma_slow_period: int = 21
    signal_period: int = 3
    ma_value_type: MaValueType = MaValueType.CLOSE
    color_buy: str = 'green'
    color_sell: str = 'red'
    visible_buy: bool = True
    visible_sell: bool = True


class MACrossStrategy(BaseStrategy):
    """Estratégia MACross OTIMIZADA para velocidade - Compatível com BaseStrategy"""

    def __init__(self, config: MACrossStrategyConfig = None):
        super().__init__(name="MACROSS")
        self.config = config or MACrossStrategyConfig()
        self.version = "2.0.0"

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        
        if len(df) < self.config.ma_slow_period:
            return df
        
        if self.config.ma_value_type == MaValueType.CLOSE:
            values = df['close'].values
        elif self.config.ma_value_type == MaValueType.HL2:
            values = (df['high'].values + df['low'].values) / 2
        else:
            values = df['close'].values
        
        fast_ma = self._calc_sma_rapido(values, self.config.ma_fast_period)
        slow_ma = self._calc_sma_rapido(values, self.config.ma_slow_period)
        
        if fast_ma is not None:
            df['ma_fast'] = fast_ma
        if slow_ma is not None:
            df['ma_slow'] = slow_ma
        
        return df

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df['signal'] = 0
        df['confidence'] = 0.0
        
        if len(df) < self.config.ma_slow_period + 5:
            return df
        
        signal, confidence = self.analyze_rapido(df)
        
        if signal:
            if signal == 'call':
                df.loc[df.index[-1], 'signal'] = 1
                df.loc[df.index[-1], 'confidence'] = confidence
            elif signal == 'put':
                df.loc[df.index[-1], 'signal'] = -1
                df.loc[df.index[-1], 'confidence'] = confidence
        
        return df

    def analyze(self, df: pd.DataFrame) -> Tuple[Optional[str], float]:
        return self.analyze_rapido(df)
    
    def analyze_rapido(self, df: pd.DataFrame) -> Tuple[Optional[str], float]:
        try:
            if df is None or len(df) < self.config.ma_slow_period + 5:
                return None, 0.0

            if self.config.ma_value_type == MaValueType.CLOSE:
                values = df['close'].values
            elif self.config.ma_value_type == MaValueType.HL2:
                values = (df['high'].values + df['low'].values) / 2
            else:
                values = df['close'].values
            
            fast_ma = self._calc_sma_rapido(values, self.config.ma_fast_period)
            slow_ma = self._calc_sma_rapido(values, self.config.ma_slow_period)
            
            if fast_ma is None or slow_ma is None:
                return None, 0.0
            
            current_fast = fast_ma[-1]
            current_slow = slow_ma[-1]
            prev_fast = fast_ma[-2] if len(fast_ma) >= 2 else current_fast
            prev_slow = slow_ma[-2] if len(slow_ma) >= 2 else current_slow
            
            if prev_fast <= prev_slow and current_fast > current_slow:
                strength = abs(current_fast - current_slow) / (abs(current_slow) + 0.0001)
                confidence = min(0.6 + strength * 2, 0.9)
                return 'call', confidence
                
            elif prev_fast >= prev_slow and current_fast < current_slow:
                strength = abs(current_fast - current_slow) / (abs(current_slow) + 0.0001)
                confidence = min(0.6 + strength * 2, 0.9)
                return 'put', confidence
            
            return None, 0.0
            
        except Exception as e:
            return None, 0.0
    
    def _calc_sma_rapido(self, values, period):
        try:
            if len(values) < period:
                return None
                
            sma = np.zeros(len(values))
            cumsum = np.cumsum(values)
            sma[period-1:] = (cumsum[period-1:] - np.concatenate(([0], cumsum[:len(values)-period]))) / period
            sma[:period-1] = sma[period-1]
            
            return sma
        except:
            return None