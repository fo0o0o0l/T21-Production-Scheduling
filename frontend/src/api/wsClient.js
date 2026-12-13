// WebSocket 实时推送客户端（支持断线自动重连与心跳保活）
// 调用方：src/stores/systemStore.js。
export class SimulationWsClient {
  constructor(onMessage, onStatusChange) {
    this.url = import.meta.env.VITE_WS_URL || 'ws://127.0.0.1:8000/ws/simulation'
    this.onMessage = onMessage
    this.onStatusChange = onStatusChange
    this.ws = null
    this.pingTimer = null
    this.reconnectTimer = null
    this.manualClose = false
  }

  connect() {
    this.manualClose = false
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    this.onStatusChange('connecting')
    this.ws = new WebSocket(this.url)

    this.ws.onopen = () => {
      this.onStatusChange('connected')
      this.startPing()
    }

    this.ws.onmessage = (event) => {
      try {
        const frame = JSON.parse(event.data)
        this.onMessage(frame)
      } catch {
        // 忽略非法 JSON 帧
      }
    }

    this.ws.onclose = () => {
      this.stopPing()
      this.onStatusChange('disconnected')
      if (!this.manualClose) {
        this.reconnectTimer = setTimeout(() => this.connect(), 3000)
      }
    }

    this.ws.onerror = () => {
      this.onStatusChange('disconnected')
    }
  }

  startPing() {
    this.stopPing()
    this.pingTimer = setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send('ping')
      }
    }, 15000)
  }

  stopPing() {
    if (this.pingTimer) {
      clearInterval(this.pingTimer)
      this.pingTimer = null
    }
  }

  close() {
    this.manualClose = true
    this.stopPing()
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.ws) {
      this.ws.close()
      this.ws = null
    }
  }
}
