<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

type Status = {
  connected: boolean
  link: string
  address: string
  error: string
  firmware: string
  battery: number | null
  longName: string
  logging: boolean
  pin: string
}

type NodeRow = {
  id: string
  longName: string
  shortName: string
  lastHeard: number | null
  snr: number | null
  battery: number | null
  latitude: number | null
  longitude: number | null
  altitude: number | null
  isSelf: boolean
}

type Fix = {
  latitude: number | null
  longitude: number | null
  altitude: number | null
  ageSeconds: number | null
  locationSource: string | null
  longName: string
}

const link = ref<'ble' | 'serial'>('ble')
const address = ref('')
const ports = ref<string[]>([])
const devices = ref<{ address: string; name: string }[]>([])
const status = ref<Status | null>(null)
const ssid = ref('')
const nodes = ref<NodeRow[]>([])
const position = ref<Fix | null>(null)
const lines = ref<string[]>([])
const message = ref('')
const busy = ref('')
let timer = 0

const connected = computed(() => status.value?.connected === true)

async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data.error || `request failed (${response.status})`)
  }
  return data as T
}

async function refresh() {
  status.value = await api<Status>('/api/v1/status')
  if (status.value.link) link.value = status.value.link as 'ble' | 'serial'
  if (status.value.address) address.value = status.value.address
  const log = await api<{ lines: string[] }>('/api/v1/log')
  lines.value = log.lines
  if (!status.value.connected) {
    nodes.value = []
    position.value = null
    return
  }
  const nodeBody = await api<{ nodes: NodeRow[] }>('/api/v1/nodes')
  nodes.value = nodeBody.nodes
  const fixBody = await api<{ position: Fix | null }>('/api/v1/position')
  position.value = fixBody.position
}

async function loadStatic() {
  const hotspot = await api<{ ssid: string }>('/api/v1/hotspot')
  ssid.value = hotspot.ssid
  const serial = await api<{ ports: string[] }>('/api/v1/serial-ports')
  ports.value = serial.ports
}

async function run(label: string, action: () => Promise<void>) {
  busy.value = label
  message.value = ''
  try {
    await action()
    await refresh()
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err)
  } finally {
    busy.value = ''
  }
}

function connect() {
  return run('Connecting', async () => {
    await api('/api/v1/connect', 'POST', { link: link.value, address: address.value })
  })
}

function scan() {
  return run('Scanning', async () => {
    const body = await api<{ devices: { address: string; name: string }[] }>('/api/v1/scan', 'POST')
    devices.value = body.devices
    if (body.devices[0] && !address.value) address.value = body.devices[0].address
  })
}

function matchName() {
  return run('Setting name', async () => {
    await api('/api/v1/name', 'POST')
  })
}

function toggleLog() {
  const path = status.value?.logging ? '/api/v1/log/stop' : '/api/v1/log/start'
  return run('Log', async () => {
    await api(path, 'POST')
  })
}

async function downloadLog() {
  const response = await fetch('/api/v1/log/download')
  const text = await response.text()
  const blob = new Blob([text], { type: 'text/plain' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'mesh.log'
  anchor.click()
  URL.revokeObjectURL(url)
}

function heard(stamp: number | null) {
  if (!stamp) return '—'
  const age = Math.max(0, Math.floor(Date.now() / 1000 - stamp))
  if (age < 60) return `${age}s`
  if (age < 3600) return `${Math.floor(age / 60)}m`
  return `${Math.floor(age / 3600)}h`
}

function coord(value: number | null | undefined) {
  return value == null ? '—' : value.toFixed(6)
}

onMounted(async () => {
  await loadStatic()
  await refresh()
  timer = window.setInterval(() => {
    refresh().catch((err) => {
      message.value = err instanceof Error ? err.message : String(err)
    })
  }, 3000)
})

onUnmounted(() => window.clearInterval(timer))
</script>

<template>
  <header>
    <h1>Mesh</h1>
    <p>Vehicle radio. Position still comes from the Artemis UART.</p>
  </header>
  <main>
    <p v-if="message" class="error">{{ message }}</p>

    <section class="card">
      <h2>Link</h2>
      <div class="row">
        <label>
          Transport
          <select v-model="link">
            <option value="ble">Bluetooth</option>
            <option value="serial">Serial</option>
          </select>
        </label>
        <label v-if="link === 'ble'">
          Address
          <input v-model="address" placeholder="blank uses the only radio" />
        </label>
        <label v-else>
          Port
          <input v-model="address" :placeholder="ports[0] || '/dev/ttyAMA0'" list="ports" />
          <datalist id="ports">
            <option v-for="port in ports" :key="port" :value="port" />
          </datalist>
        </label>
        <button :disabled="!!busy" @click="connect">{{ busy === 'Connecting' ? 'Connecting…' : 'Connect' }}</button>
        <button v-if="link === 'ble'" class="secondary" :disabled="!!busy" @click="scan">Scan</button>
        <button class="secondary" :disabled="!connected || !!busy" @click="run('Disconnect', () => api('/api/v1/disconnect', 'POST'))">Disconnect</button>
      </div>
      <p v-if="devices.length">Found: {{ devices.map((d) => d.name || d.address).join(', ') }}</p>
      <p v-if="link === 'ble'">First pair uses PIN {{ status?.pin || '123456' }} on this computer.</p>
    </section>

    <section class="card">
      <h2>Status</h2>
      <div class="stats">
        <div><span>Connection</span>{{ connected ? status?.link : 'not connected' }}</div>
        <div><span>Mesh name</span>{{ status?.longName || '—' }}</div>
        <div><span>Firmware</span>{{ status?.firmware || '—' }}</div>
        <div><span>Battery</span>{{ status?.battery == null ? '—' : status.battery + '%' }}</div>
        <div><span>WiFi name</span>{{ ssid || '—' }}</div>
      </div>
      <p v-if="status?.error" class="error">{{ status.error }}</p>
      <div class="row">
        <button :disabled="!connected || !!busy" @click="matchName">Match WiFi name</button>
      </div>
    </section>

    <section class="card">
      <h2>Position</h2>
      <p>Fix the radio decoded from the Artemis UART.</p>
      <div class="stats">
        <div><span>Latitude</span>{{ coord(position?.latitude) }}</div>
        <div><span>Longitude</span>{{ coord(position?.longitude) }}</div>
        <div><span>Altitude</span>{{ position?.altitude ?? '—' }}</div>
        <div><span>Age</span>{{ position?.ageSeconds == null ? '—' : position.ageSeconds + 's' }}</div>
        <div><span>Source</span>{{ position?.locationSource || '—' }}</div>
      </div>
    </section>

    <section class="card">
      <h2>Nodes</h2>
      <table>
        <thead>
          <tr><th>Name</th><th>Heard</th><th>SNR</th><th>Battery</th><th>Position</th></tr>
        </thead>
        <tbody>
          <tr v-for="node in nodes" :key="node.id" :class="{ self: node.isSelf }">
            <td>{{ node.longName || node.shortName || node.id }}</td>
            <td>{{ heard(node.lastHeard) }}</td>
            <td>{{ node.snr ?? '—' }}</td>
            <td>{{ node.battery == null ? '—' : node.battery + '%' }}</td>
            <td>{{ coord(node.latitude) }}, {{ coord(node.longitude) }}</td>
          </tr>
          <tr v-if="!nodes.length"><td colspan="5">No nodes yet.</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Log</h2>
      <div class="row">
        <button :disabled="!!busy" @click="toggleLog">{{ status?.logging ? 'Stop' : 'Start' }}</button>
        <button class="secondary" @click="downloadLog">Download</button>
        <button class="secondary" :disabled="!connected || !!busy" @click="run('Reboot', () => api('/api/v1/reboot', 'POST'))">Reboot radio</button>
      </div>
      <pre>{{ lines.join('\n') || 'Log is idle.' }}</pre>
    </section>
  </main>
</template>
