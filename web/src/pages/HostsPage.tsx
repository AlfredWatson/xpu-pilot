import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Columns2,
  Pin,
  PinOff,
  Plus,
  RefreshCw,
  Rows2,
  Server,
  Terminal,
  Trash2,
  Upload,
} from 'lucide-react'
import { api, HostItem, HostTelemetrySnapshot, SSHCandidate } from '../api/client'
import { HostDetailCard, TelemetryHistory } from '../components/HostDetailCard'

const PINNED_STORAGE_KEY = 'xpu_pilot_pinned_hosts'

function loadPinnedHosts(): string[] {
  try {
    const raw = localStorage.getItem(PINNED_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

export function HostsPage() {
  const [hosts, setHosts] = useState<HostItem[]>([])
  const [loading, setLoading] = useState(false)
  const [probingId, setProbingId] = useState<string | null>(null)
  const [showImport, setShowImport] = useState(false)
  const [candidates, setCandidates] = useState<SSHCandidate[]>([])
  const [selectedAliases, setSelectedAliases] = useState<string[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [form, setForm] = useState({
    name: '',
    ssh_host: '',
    ssh_port: 22,
    ssh_user: 'root',
    ssh_identity_file: '',
    ssh_password: '',
    ssh_proxy_jump: '',
    use_sudo_docker: false,
    remote_image_upload_dir: '',
    offline_mode: false,
  })
  const [error, setError] = useState<string | null>(null)

  const [pinnedIds, setPinnedIds] = useState<string[]>(loadPinnedHosts)
  const [activeHostId, setActiveHostId] = useState<string | null>(null)
  const [twoColLayout, setTwoColLayout] = useState(false)
  const [pageVisible, setPageVisible] = useState(() =>
    typeof document !== 'undefined' ? document.visibilityState !== 'hidden' : true,
  )
  const [telemetryMap, setTelemetryMap] = useState<Record<string, HostTelemetrySnapshot>>({})
  const [historyMap, setHistoryMap] = useState<Record<string, TelemetryHistory>>({})

  const wsRef = useRef<WebSocket | null>(null)

  const refresh = async () => {
    setLoading(true)
    try {
      setHosts(await api.listHosts())
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void refresh()
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem(PINNED_STORAGE_KEY, JSON.stringify(pinnedIds))
    } catch {
      /* ignore */
    }
  }, [pinnedIds])

  useEffect(() => {
    const onVis = () => setPageVisible(document.visibilityState !== 'hidden')
    document.addEventListener('visibilitychange', onVis)
    return () => document.removeEventListener('visibilitychange', onVis)
  }, [])

  const hostIdsSet = useMemo(() => new Set(hosts.map((h) => h.id)), [hosts])

  const monitoredHostIds = useMemo(() => {
    const validPinned = pinnedIds.filter((id) => hostIdsSet.has(id))
    const list = [...validPinned]
    if (activeHostId && hostIdsSet.has(activeHostId) && !list.includes(activeHostId)) {
      list.push(activeHostId)
    }
    return list
  }, [pinnedIds, activeHostId, hostIdsSet])

  const monitoredKey = monitoredHostIds.join(',')

  // Demand-driven WebSocket: only connect when at least 1 detail card is open/pinned & tab visible
  useEffect(() => {
    if (monitoredHostIds.length === 0 || !pageVisible) {
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
      return
    }

    const sendSubscribe = (ws: WebSocket, ids: string[]) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: 'subscribe', host_ids: ids }))
      }
    }

    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      sendSubscribe(wsRef.current, monitoredHostIds)
      return
    }

    if (wsRef.current && wsRef.current.readyState === WebSocket.CONNECTING) {
      return
    }

    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/api/hosts/ws/monitor`)
    wsRef.current = ws

    ws.onopen = () => {
      const currentIds = monitoredKey ? monitoredKey.split(',') : []
      sendSubscribe(ws, currentIds)
    }

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'telemetry' && msg.host_id && msg.snapshot) {
          const hid = String(msg.host_id)
          const snap = msg.snapshot as HostTelemetrySnapshot
          setTelemetryMap((prev) => ({ ...prev, [hid]: snap }))

          setHistoryMap((prev) => {
            const cur = prev[hid] || { cpu: [], gpuUtil: {} }
            const nextCpu =
              msg.tier === 'medium' && snap.host_resources?.cpu_usage_pct !== null && snap.host_resources?.cpu_usage_pct !== undefined
                ? [...cur.cpu.slice(-23), snap.host_resources.cpu_usage_pct]
                : cur.cpu

            let nextGpu = cur.gpuUtil
            if (msg.tier === 'fast' || msg.tier === 'snapshot') {
              nextGpu = { ...cur.gpuUtil }
              for (const xpu of snap.xpu_summaries || []) {
                if (!xpu.available) continue
                for (const dev of xpu.devices) {
                  if (dev.utilization_pct !== null && dev.utilization_pct !== undefined) {
                    const k = `${dev.vendor}:${dev.index}`
                    nextGpu[k] = [...(nextGpu[k] || []).slice(-23), dev.utilization_pct]
                  }
                }
              }
            }

            return { ...prev, [hid]: { cpu: nextCpu, gpuUtil: nextGpu } }
          })
        }
      } catch {
        /* ignore */
      }
    }

    ws.onclose = () => {
      if (wsRef.current === ws) {
        wsRef.current = null
      }
    }
  }, [monitoredKey, pageVisible])

  // Close WS unconditionally when leaving HostsPage
  useEffect(() => {
    return () => {
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [])

  const handleRefreshTiers = (hostId: string, tiers: string[]) => {
    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: 'refresh', host_id: hostId, tiers }))
    } else {
      void api.getHostTelemetry(hostId, tiers.join(',')).then((snap) => {
        setTelemetryMap((prev) => ({ ...prev, [hostId]: snap }))
      })
    }
  }

  const togglePin = (hostId: string) => {
    setPinnedIds((prev) => {
      if (prev.includes(hostId)) {
        return prev.filter((id) => id !== hostId)
      }
      return [...prev, hostId]
    })
  }

  const handleRowClick = (hostId: string) => {
    if (pinnedIds.includes(hostId)) return
    setActiveHostId((prev) => (prev === hostId ? null : hostId))
  }

  const handleProbe = async (hostId: string) => {
    setProbingId(hostId)
    setError(null)
    try {
      await api.probeHost(hostId)
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setProbingId(null)
    }
  }

  const openSSHImport = async () => {
    setError(null)
    try {
      const list = await api.scanSSH()
      setCandidates(list)
      setSelectedAliases([])
      setShowImport(true)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const submitSSHImport = async () => {
    if (!selectedAliases.length) return
    setLoading(true)
    try {
      await api.importSSH(selectedAliases)
      setShowImport(false)
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const submitManualHost = async () => {
    setLoading(true)
    setError(null)
    try {
      await api.addHost({
        ...form,
        ssh_identity_file: form.ssh_identity_file || null,
        ssh_password: form.ssh_password || null,
        ssh_proxy_jump: form.ssh_proxy_jump || null,
        remote_image_upload_dir: form.remote_image_upload_dir || null,
      })
      setShowAdd(false)
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">节点与算力监控</h1>
          <p className="text-sm text-slate-400">
            点击主机行查看实时详情，支持固定多台服务器组成监控看板；未展开详情卡片时零后台轮巡
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={openSSHImport}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-200 hover:bg-slate-700"
          >
            <Upload className="h-4 w-4 text-sky-400" />
            从 ~/.ssh/config 导入
          </button>
          <button
            onClick={() => setShowAdd(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-sm font-medium text-white hover:bg-sky-500"
          >
            <Plus className="h-4 w-4" />
            手动添加 SSH 主机
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Compact Host List */}
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-800 bg-slate-900 text-xs text-slate-400">
            <tr>
              <th className="px-4 py-3 font-medium">主机名称</th>
              <th className="px-4 py-3 font-medium">连接地址</th>
              <th className="px-4 py-3 font-medium">系统与架构</th>
              <th className="px-4 py-3 font-medium">算力卡概览</th>
              <th className="px-4 py-3 font-medium">Docker</th>
              <th className="px-4 py-3 font-medium text-right">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {hosts.map((h) => {
              const snap = h.probe_snapshot
              const sys = snap?.system
              const dk = snap?.docker
              const live = telemetryMap[h.id]
              const xpus = (live?.xpu_summaries?.length ? live.xpu_summaries : snap?.xpu_summaries || []).filter(
                (x) => x.available,
              )
              const isPinned = pinnedIds.includes(h.id)
              const isOpen = isPinned || activeHostId === h.id

              return (
                <tr
                  key={h.id}
                  onClick={() => handleRowClick(h.id)}
                  className={`cursor-pointer transition ${
                    isOpen ? 'bg-sky-950/35 hover:bg-sky-950/50' : 'hover:bg-slate-800/40'
                  }`}
                >
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2.5">
                      <Server className={`h-4 w-4 shrink-0 ${isOpen ? 'text-sky-400' : 'text-slate-400'}`} />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-white">{h.name}</span>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-300">
                            {h.is_local ? '本机' : h.source === 'ssh_config' ? 'SSH Config' : 'SSH'}
                          </span>
                          {isPinned && (
                            <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[11px] text-sky-300">
                              已固定
                            </span>
                          )}
                          {isOpen && (
                            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" title="实时监控中" />
                          )}
                        </div>
                        {h.last_error && <div className="text-[11px] text-rose-400 truncate max-w-xs">{h.last_error}</div>}
                      </div>
                    </div>
                  </td>

                  <td className="px-4 py-3 text-xs font-mono text-slate-300">
                    {h.is_local ? 'localhost' : `${h.ssh_user || 'root'}@${h.ssh_host}:${h.ssh_port}`}
                  </td>

                  <td className="px-4 py-3 text-xs">
                    {sys ? (
                      <div>
                        <div className="text-slate-200">
                          {sys.distro_name} {sys.distro_version}
                        </div>
                        <div className="text-sky-400">
                          {sys.oci_platform} · {sys.cpu_cores} vCPU
                        </div>
                      </div>
                    ) : (
                      <span className="text-slate-500 italic">未探测</span>
                    )}
                  </td>

                  <td className="px-4 py-3 text-xs">
                    {xpus.length > 0 ? (
                      <div className="space-y-0.5">
                        {xpus.map((x) => {
                          const totalMb = x.devices.reduce((acc, d) => acc + d.memory_total_mb, 0)
                          const usedMb = x.devices.reduce((acc, d) => acc + d.memory_used_mb, 0)
                          return (
                            <div key={x.vendor} className="text-emerald-300">
                              <span className="uppercase font-medium">{x.vendor}</span> ×{x.devices.length}
                              {totalMb > 0 && (
                                <span className="text-slate-400 ml-1.5">
                                  ({Math.round(usedMb / 1024)}/{Math.round(totalMb / 1024)} GB)
                                </span>
                              )}
                            </div>
                          )
                        })}
                      </div>
                    ) : (
                      <span className="text-slate-500">{sys ? 'CPU / 无加速卡' : '-'}</span>
                    )}
                  </td>

                  <td className="px-4 py-3 text-xs">
                    {dk ? (
                      dk.daemon_running ? (
                        <span className="text-emerald-400">v{dk.version}</span>
                      ) : (
                        <span className="text-amber-400">未运行</span>
                      )
                    ) : (
                      <span className="text-slate-500">-</span>
                    )}
                  </td>

                  <td className="px-4 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                    <div className="inline-flex items-center gap-1">
                      <button
                        onClick={() => togglePin(h.id)}
                        className={`rounded-md border p-1.5 text-xs transition ${
                          isPinned
                            ? 'border-sky-500/60 bg-sky-500/20 text-sky-300'
                            : 'border-slate-700 text-slate-400 hover:bg-slate-800 hover:text-white'
                        }`}
                        title={isPinned ? '取消固定' : '固定详情卡片'}
                      >
                        {isPinned ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
                      </button>
                      <button
                        onClick={() => void handleProbe(h.id)}
                        disabled={probingId === h.id || loading}
                        className="rounded-md border border-slate-700 p-1.5 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                        title="探测主机环境"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 ${probingId === h.id ? 'animate-spin' : ''}`} />
                      </button>
                      {!h.is_local && (
                        <button
                          onClick={async () => {
                            await api.deleteHost(h.id)
                            setPinnedIds((prev) => prev.filter((id) => id !== h.id))
                            if (activeHostId === h.id) setActiveHostId(null)
                            await refresh()
                          }}
                          className="rounded-md border border-slate-800 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-400"
                          title="移除主机"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Monitoring Board */}
      {monitoredHostIds.length > 0 ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs text-slate-400">
              实时监控看板 ({monitoredHostIds.length} 台主机在线订阅中 · 显卡/进程 3s · 主机/SSH 10s · 存储 90s)
            </div>
            {monitoredHostIds.length >= 2 && (
              <button
                onClick={() => setTwoColLayout((v) => !v)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
              >
                {twoColLayout ? <Rows2 className="h-3.5 w-3.5" /> : <Columns2 className="h-3.5 w-3.5" />}
                {twoColLayout ? '切换单列宽屏' : '切换双列并排'}
              </button>
            )}
          </div>

          <div className={twoColLayout && monitoredHostIds.length >= 2 ? 'grid gap-4 xl:grid-cols-2' : 'space-y-4'}>
            {monitoredHostIds.map((hid) => {
              const host = hosts.find((x) => x.id === hid)
              if (!host) return null
              const isPinned = pinnedIds.includes(hid)
              return (
                <HostDetailCard
                  key={hid}
                  host={host}
                  telemetry={telemetryMap[hid]}
                  history={historyMap[hid]}
                  isPinned={isPinned}
                  isProbing={probingId === hid}
                  onTogglePin={() => togglePin(hid)}
                  onClose={() => setActiveHostId((cur) => (cur === hid ? null : cur))}
                  onProbe={() => void handleProbe(hid)}
                  onRefreshTiers={(tiers) => handleRefreshTiers(hid, tiers)}
                />
              )
            })}
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center text-sm text-slate-400">
          点击上方任意主机行展开实时资源监控详情（支持固定多张卡片并排监控）；未打开详情时后台保持零轮巡。
        </div>
      )}

      {showImport && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex items-center gap-2 text-white font-semibold">
              <Terminal className="h-4 w-4 text-sky-400" />
              从 ~/.ssh/config 导入远程服务器
            </div>
            <div className="max-h-64 overflow-y-auto space-y-2">
              {candidates.length === 0 && <p className="text-sm text-slate-400">未检测到可用的 SSH Host。</p>}
              {candidates.map((c) => {
                const checked = selectedAliases.includes(c.alias)
                return (
                  <label
                    key={c.alias}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-sm cursor-pointer hover:border-slate-700"
                  >
                    <div className="flex items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedAliases((prev) =>
                            checked ? prev.filter((a) => a !== c.alias) : [...prev, c.alias],
                          )
                        }
                      />
                      <div>
                        <div className="font-medium text-white">{c.alias}</div>
                        <div className="text-xs text-slate-400">
                          {c.user || 'default'}@{c.hostname}:{c.port}
                          {c.proxy_jump ? ` via ${c.proxy_jump}` : ''}
                        </div>
                      </div>
                    </div>
                  </label>
                )
              })}
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShowImport(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300"
              >
                取消
              </button>
              <button
                onClick={submitSSHImport}
                disabled={selectedAliases.length === 0 || loading}
                className="rounded-lg bg-sky-600 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                导入并自动探测 ({selectedAliases.length})
              </button>
            </div>
          </div>
        </div>
      )}

      {showAdd && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-900 p-5 space-y-3">
            <h2 className="font-semibold text-white">手动添加 SSH 服务器</h2>
            <div className="grid grid-cols-2 gap-3 text-sm">
              <input
                placeholder="主机别名 (如 kylin-910b)"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="IP 或域名"
                value={form.ssh_host}
                onChange={(e) => setForm({ ...form, ssh_host: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="用户名"
                value={form.ssh_user}
                onChange={(e) => setForm({ ...form, ssh_user: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                type="number"
                placeholder="端口"
                value={form.ssh_port}
                onChange={(e) => setForm({ ...form, ssh_port: Number(e.target.value) })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="私钥路径 (可选)"
                value={form.ssh_identity_file}
                onChange={(e) => setForm({ ...form, ssh_identity_file: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                type="password"
                placeholder="SSH 密码 (可选, 本地加密)"
                value={form.ssh_password}
                onChange={(e) => setForm({ ...form, ssh_password: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="ProxyJump 跳板机 (可选)"
                value={form.ssh_proxy_jump}
                onChange={(e) => setForm({ ...form, ssh_proxy_jump: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="镜像上传目录 (如 /data/tmp)"
                value={form.remote_image_upload_dir}
                onChange={(e) => setForm({ ...form, remote_image_upload_dir: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div className="flex items-center gap-4 text-xs text-slate-300">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={form.use_sudo_docker}
                  onChange={(e) => setForm({ ...form, use_sudo_docker: e.target.checked })}
                />
                使用 sudo docker
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={form.offline_mode}
                  onChange={(e) => setForm({ ...form, offline_mode: e.target.checked })}
                />
                纯内网离线模式 (跳过远端直拉)
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowAdd(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300"
              >
                取消
              </button>
              <button
                onClick={submitManualHost}
                disabled={!form.name || !form.ssh_host || loading}
                className="rounded-lg bg-sky-600 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                保存并探测
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
