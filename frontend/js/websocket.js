/**
 * websocket.js — WebSocket 连接管理器
 * 负责与后端建立实时遥测数据连接
 */

class TelemetryWS {
  constructor() {
    this.ws = null;
    this.reconnectDelay = 2000;
    this.maxReconnectDelay = 30000;
    this.listeners = {};
    this.connected = false;
    this._reconnectTimer = null;
  }

  connect() {
    const wsUrl = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';
    this.ws = new WebSocket(wsUrl);

    this.ws.onopen = () => {
      this.connected = true;
      this.reconnectDelay = 2000;
      console.log('[WS] 已连接到 ForzaTuner 服务器');
      this._emit('wsconnect');
      // Start heartbeat
      this._pingInterval = setInterval(() => {
        if (this.ws?.readyState === WebSocket.OPEN) {
          this.ws.send(JSON.stringify({ type: 'ping' }));
        }
      }, 10000);
    };

    this.ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'telemetry') {
          this._emit('telemetry', msg.data);
        } else if (msg.type === 'idle') {
          this._emit('idle');
        } else if (msg.type === 'pong') {
          // Heartbeat response, ignored
        }
      } catch (e) {
        console.warn('[WS] 消息解析失败:', e);
      }
    };

    this.ws.onclose = () => {
      this.connected = false;
      clearInterval(this._pingInterval);
      this._emit('wsdisconnect');
      console.log(`[WS] 连接断开，${this.reconnectDelay / 1000}s 后重连...`);
      this._reconnectTimer = setTimeout(() => {
        this.reconnectDelay = Math.min(this.reconnectDelay * 1.5, this.maxReconnectDelay);
        this.connect();
      }, this.reconnectDelay);
    };

    this.ws.onerror = (err) => {
      console.warn('[WS] 连接错误:', err);
    };
  }

  on(event, callback) {
    if (!this.listeners[event]) this.listeners[event] = [];
    this.listeners[event].push(callback);
    return () => {
      this.listeners[event] = this.listeners[event].filter((cb) => cb !== callback);
    };
  }

  _emit(event, data) {
    (this.listeners[event] || []).forEach((cb) => {
      try {
        cb(data);
      } catch (e) {
        console.error('[WS] 事件处理错误:', e);
      }
    });
  }

  disconnect() {
    clearTimeout(this._reconnectTimer);
    clearInterval(this._pingInterval);
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
    }
  }
}

window.telemetryWS = new TelemetryWS();
