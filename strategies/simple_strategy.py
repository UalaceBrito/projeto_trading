"""
Estratégia simples para teste - Compatível com BaseStrategy
"""
import pandas as pd
from typing import Optional, Tuple, List, Dict
from datetime import datetime

from strategies.base_strategy import BaseStrategy


class SimpleStrategy(BaseStrategy):
    """Estratégia simples para teste - Herda de BaseStrategy"""
    
    def __init__(self):
        super().__init__(name="SIMPLE")
        self.version = "1.0.0"
    
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        return df.copy()
    
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df['signal'] = 0
        df['confidence'] = 0.0
        
        if len(df) < 3:
            return df
        
        candles = []
        for idx, row in df.iterrows():
            candles.append({
                'open': row.get('open', 0),
                'high': row.get('high', 0),
                'low': row.get('low', 0),
                'close': row.get('close', 0),
                'volume': row.get('volume', 0),
                'from': int(row.get('timestamp', idx.timestamp())) if hasattr(idx, 'timestamp') else int(idx)
            })
        
        signal = self.generate_signal(candles)
        
        if signal == 'call':
            df.loc[df.index[-1], 'signal'] = 1
            df.loc[df.index[-1], 'confidence'] = 0.6
        elif signal == 'put':
            df.loc[df.index[-1], 'signal'] = -1
            df.loc[df.index[-1], 'confidence'] = 0.6
        
        return df
    
    def generate_signal(self, candles: List[Dict]) -> str:
        if not candles or len(candles) < 3:
            return "neutral"
        
        last = candles[-1]['close']
        prev = candles[-2]['close']
        prev2 = candles[-3]['close']
        
        if last > prev and prev > prev2:
            return "call"
        elif last < prev and prev < prev2:
            return "put"
        
        return "neutral"
    
    def analyze(self, df: pd.DataFrame) -> Tuple[Optional[str], float]:
        try:
            df_with_signals = self.generate_signals(df)
            
            if len(df_with_signals) > 0:
                last_signal = df_with_signals.iloc[-1]['signal']
                last_confidence = df_with_signals.iloc[-1]['confidence']
                
                if last_signal == 1:
                    return 'call', last_confidence
                elif last_signal == -1:
                    return 'put', last_confidence
            
            return None, 0.0
            
        except Exception as e:
            return None, 0.0