# api/app.py
from __future__ import annotations

import sys
import os
import time
import threading
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import json

import pandas as pd
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from flask_socketio import SocketIO, emit

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
load_dotenv()

# ========== IMPORTAÇÃO CORRIGIDA DA API IQ OPTION ==========
try:
    from iqoptionapi.stable_api import IQ_Option
    IQ_OPTION_AVAILABLE = True
    logger.info("✅ iqoptionapi importada com sucesso")
except ImportError as e:
    logger.error(f"❌ Erro ao importar iqoptionapi: {e}")
    logger.error("Execute: pip install git+https://github.com/iqoptionapi/iqoptionapi.git@master")
    sys.exit(1)

# ========== PATCHES PARA EVITAR TRAVAMENTOS ==========
IS_WINDOWS = sys.platform == "win32"

def patch_iqoption_api():
    """Aplica patches para timeouts no Windows."""
    if not hasattr(IQ_Option, "get_candles"):
        return
    original_get_candles = IQ_Option.get_candles
    def patched_get_candles(self, asset, interval, count, endtime):
        for attempt in range(2):
            try:
                result = None
                event = threading.Event()
                def target():
                    nonlocal result
                    try:
                        result = original_get_candles(self, asset, interval, count, endtime)
                    finally:
                        event.set()
                thread = threading.Thread(target=target, daemon=True)
                thread.start()
                if event.wait(10):
                    return result
                else:
                    logger.warning(f"Timeout get_candles {asset}")
                    continue
            except Exception as e:
                logger.error(f"Erro get_candles: {e}")
                continue
        return None
    IQ_Option.get_candles = patched_get_candles

    original_buy = IQ_Option.buy
    def patched_buy(self, amount, asset, direction, duration):
        for attempt in range(2):
            try:
                result_check = None
                result_id = None
                event = threading.Event()
                def target():
                    nonlocal result_check, result_id
                    try:
                        result_check, result_id = original_buy(self, amount, asset, direction, duration)
                    finally:
                        event.set()
                thread = threading.Thread(target=target, daemon=True)
                thread.start()
                if event.wait(15):
                    return result_check, result_id
                else:
                    logger.warning(f"Timeout buy {asset}")
                    continue
            except Exception as e:
                logger.error(f"Erro buy: {e}")
                continue
        return False, None
    IQ_Option.buy = patched_buy

patch_iqoption_api()

# ========== CLASSE DE CONEXÃO (ENXUTA) ==========
class TradingBotWeb:
    VALID_OTC_ASSETS = [
        "EURUSD-OTC", "GBPUSD-OTC", "USDJPY-OTC", "AUDUSD-OTC",
        "USDCAD-OTC", "USDCHF-OTC", "NZDUSD-OTC", "EURGBP-OTC",
        "EURJPY-OTC", "GBPJPY-OTC", "EURCHF-OTC", "GBPCHF-OTC",
        "CADJPY-OTC", "AUDJPY-OTC", "EURCAD-OTC", "GBPCAD-OTC"
    ]

    def __init__(self, email, password, account_type="PRACTICE"):
        self.email = email
        self.password = password
        self.account_type = account_type.upper()
        self.connected = False
        self.api = None
        self.balance = 0.0
        self.lock = threading.RLock()

    def connect(self):
        try:
            self.api = IQ_Option(self.email, self.password)
            ok, reason = self.api.connect()
            if not ok:
                logger.error(f"Falha na conexão: {reason}")
                return False, None, 0.0
            self.connected = True
            self.api.change_balance("REAL" if self.account_type == "REAL" else "PRACTICE")
            self.balance = float(self.api.get_balance())
            logger.info(f"Conectado. Saldo: ${self.balance}")
            return True, getattr(self.api, 'ssid', None), self.balance
        except Exception as e:
            logger.error(f"Erro na conexão: {e}")
            return False, None, 0.0

    def get_candles_safe(self, asset, interval, count):
        if not self.connected:
            return None
        try:
            candles = self.api.get_candles(asset, interval, count, time.time())
            if candles:
                return [{'open': c['open'], 'high': c['max'], 'low': c['min'], 'close': c['close'], 'from': c['from']} for c in candles]
        except:
            pass
        return None

    def place_trade(self, asset, amount, direction, duration):
        if not self.connected:
            return False, None, "Not connected"
        try:
            check, trade_id = self.api.buy(amount, asset, direction, duration)
            return check, trade_id, None if check else "Failed"
        except Exception as e:
            return False, None, str(e)

    def disconnect(self):
        self.connected = False
        self.api = None

# ========== FLASK APP ==========
app = Flask(__name__)
app.config['SECRET_KEY'] = 'macross-secret'
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*")

bot_instance = None
robot_service = None

@app.route("/")
def index():
    return send_from_directory(ROOT_DIR / "ui" / "templates", "index.html")

@app.route("/api/iqoption/connect", methods=["POST"])
def api_connect():
    global bot_instance, robot_service
    data = request.json
    email = data.get("email")
    password = data.get("password")
    account_type = data.get("account_type", "PRACTICE")

    bot_instance = TradingBotWeb(email, password, account_type)
    ok, ssid, balance = bot_instance.connect()
    if not ok:
        return jsonify({"success": False, "error": "Authentication failed"}), 401

    # Inicializar serviço do robô (simplificado)
    try:
        from api.robot_service import RobotService
        robot_service = RobotService()
        robot_service.initialize(bot_instance, strategy_name=data.get("strategy", "hacker"))
    except Exception as e:
        logger.warning(f"RobotService não carregado: {e}")

    return jsonify({"success": True, "balance": balance, "ssid": ssid})

@app.route("/api/iqoption/start", methods=["POST"])
def api_start():
    if not robot_service:
        return jsonify({"success": False, "error": "Robot not initialized"}), 400
    data = request.json
    config = data.get("config", {})
    robot_service.start(
        amount=float(data.get("amount", 2.0)),
        asset=data.get("asset", "EURUSD-OTC"),
        duration_min=int(data.get("duration_min", 1)),
        auto_trade=True,
        config=config
    )
    return jsonify({"success": True, "message": "Robot started"})

@app.route("/api/iqoption/stop", methods=["POST"])
def api_stop():
    if robot_service:
        robot_service.stop()
    return jsonify({"success": True})

@app.route("/api/iqoption/status", methods=["GET"])
def api_status():
    return jsonify({
        "connected": bot_instance.connected if bot_instance else False,
        "balance": bot_instance.balance if bot_instance else 0
    })

if __name__ == "__main__":
    print("=" * 50)
    print("MACROSS TRADER - Servidor rodando")
    print("=" * 50)
    socketio.run(app, host="0.0.0.0", port=5000, debug=False, use_reloader=False)