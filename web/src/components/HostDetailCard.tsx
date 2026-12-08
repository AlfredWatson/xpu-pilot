import { useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Check,
  Copy,
  Cpu,
  HardDrive,
  Network,
  Pin,
  PinOff,
  RefreshCw,
  Server,
  Terminal,
  Thermometer,
  Wifi,
  X,
  Zap,
} from 'lucide-react'
import { HostItem, HostTelemetrySnapshot, StorageMountInfo, XPUDevice } from '../api/client'

export interface TelemetryHistory {
  cpu: number[]
  gpuUtil: Record<string, number[]>
}

function fmtBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let val = bytes
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx++
  }
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`
}

function fmtRate(bps: number | null | undefined): string {
  if (bps === null || bps === undefined) return '-'
  return `${fmtBytes(bps)}/s`
}

function fmtUptime(seconds: number): string {
  if (!seconds || seconds <= 0) return '-'
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (d > 0) return `${d}d ${h}h ${m}m`
  if (h > 0) return `${h}h ${m}m`
  return `${m}m`
}

function fmtTimeShort(iso: string | null): string {
  if (!iso) return '等待中'
  try {
    return new Date(iso).toLocaleTimeString('zh-CN', { hour12: false })
  } catch {
    return iso
  }
}

function Sparkline({ data, color = '#10b981' }: { data: number[]; color?: string }) {
  if (data.length < 2) return null
  const w = 88
  const h = 22
  const pts = data.slice(-24)
  const step = w / Math.max(1, pts.length - 1)
  const points = pts
    .map((v, i) => {
      const clamped = Math.max(0, Math.min(100, v))
      const x = (i * step).toFixed(1)
      const y = (h - (clamped / 100) * (h - 4) - 2).toFixed(1)
      return `${x},${y}`
    })
    .join(' ')
  return (
    <svg width={w} height={h} className="shrink-0 overflow-visible opacity-85">
      <polyline fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" points={points} />
    </svg>
  )
}

function StorageRow({ m }: { m: StorageMountInfo }) {
  const barColor =
    m.status === 'timeout' || m.status === 'error'
      ? 'bg-rose-500'
      : m.usage_pct >= 90
        ? 'bg-rose-500'
        : m.usage_pct >= 75
          ? 'bg-amber-500'
          : m.is_network
            ? 'bg-indigo-500'
            : 'bg-sky-500'

  return (
    <div className="rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 text-xs space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="font-mono font-medium text-slate-100 truncate" title={m.mount_point}>
            {m.mount_point}
          </span>
          <span
            className={`rounded px-1.5 py-0.5 text-[10px] font-mono ${
              m.is_network ? 'bg-indigo-500/20 text-indigo-300' : 'bg-slate-800 text-slate-300'
            }`}
          >
            {m.fs_type || (m.is_network ? 'netfs' : 'disk')}
          </span>
          {m.role_tags.map((tag) => (
            <span key={tag} className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] text-sky-300">
              {tag}
            </span>
          ))}
        </div>
        <div className="text-slate-300 shrink-0">
          {m.status === 'ok' ? (
            <span>
              {fmtBytes(m.used_bytes)} / {fmtBytes(m.total_bytes)} ({m.usage_pct}%) · 可用 {fmtBytes(m.free_bytes)}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 text-rose-400">
              <AlertTriangle className="h-3.5 w-3.5" />
              {m.error || m.status}
            </span>
          )}
        </div>
      </div>
      {m.status === 'ok' && (
        <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
          <div className={`h-full transition-all ${barColor}`} style={{ width: `${Math.min(100, m.usage_pct)}%` }} />
        </div>
      )}
      {m.device && <div className="text-[11px] font-mono text-slate-500 truncate">{m.device}</div>}
    </div>
  )
}

export function HostDetailCard({
  host,
  telemetry,
  history,
  isPinned,
  isProbing,
  onTogglePin,
  onClose,
  onProbe,
  onRefreshTiers,
}: {
  host: HostItem
  telemetry?: HostTelemetrySnapshot
  history?: TelemetryHistory
  isPinned: boolean
  isProbing: boolean
  onTogglePin: () => void
  onClose: () => void
  onProbe: () => void
  onRefreshTiers: (tiers: string[]) => void
}) {
  const [deviceFilter, setDeviceFilter] = useState<string>('all')
  const [expandedPid, setExpandedPid] = useState<number | null>(null)
  const [copiedPid, setCopiedPid] = useState<number | null>(null)

  const snap = host.probe_snapshot
  const sys = snap?.system
  const dk = snap?.docker
  const hr = telemetry?.host_resources
  const ssh = telemetry?.ssh

  // Prefer live fast-tier XPU summaries, fallback to probe_snapshot
  const xpuSummaries =
    telemetry && telemetry.xpu_summaries.length > 0 ? telemetry.xpu_summaries : snap?.xpu_summaries || []
  const activeXpus = xpuSummaries.filter((x) => x.available)
  const allDevices: XPUDevice[] = activeXpus.flatMap((x) => x.devices)
  const processes = telemetry?.xpu_processes || []
  const filteredProcesses =
    deviceFilter === 'all' ? processes : processes.filter((p) => `${p.vendor}:${p.device_index}` === deviceFilter)

  const localMounts = (telemetry?.storage_mounts || []).filter((m) => !m.is_network)
  const netMounts = (telemetry?.storage_mounts || []).filter((m) => m.is_network)

  const memTotal = hr?.memory_total_bytes || sys?.memory_total_bytes || 0
  const memUsed = hr?.memory_used_bytes ?? Math.max(0, memTotal - (sys?.memory_available_bytes || 0))
  const memPct = memTotal > 0 ? Math.round((memUsed / memTotal) * 100) : 0
  const swapTotal = hr?.swap_total_bytes || 0
  const swapUsed = hr?.swap_used_bytes || 0
  const swapPct = swapTotal > 0 ? Math.round((swapUsed / swapTotal) * 100) : 0

  const copyCommand = async (pid: number, cmd: string) => {
    try {
      await navigator.clipboard.writeText(cmd)
      setCopiedPid(pid)
      setTimeout(() => setCopiedPid((cur) => (cur === pid ? null : cur)), 1500)
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="rounded-xl border border-slate-700/80 bg-slate-900/85 p-5 space-y-5 shadow-lg">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className={`rounded-lg p-2.5 ${isPinned ? 'bg-sky-500/20 text-sky-400' : 'bg-slate-800 text-sky-400'}`}>
            <Server className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-white">{host.name}</h2>
              <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                {host.is_local ? '本机' : host.source === 'ssh_config' ? 'SSH Config' : 'SSH 手动'}
              </span>
              {ssh ? (
                ssh.connected ? (
                  <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-300">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    {host.is_local ? '本机实时监控中' : `SSH 在线 (${ssh.rtt_ms ?? '-'} ms)`}
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-2 py-0.5 text-xs text-rose-300">
                    SSH 断开
                  </span>
                )
              ) : (
                <span className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-400">
                  连接采集通道中...
                </span>
              )}
              {host.offline_mode && (
                <span className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-300">纯内网离线</span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400">
              <span>{host.is_local ? 'Local Executor' : `${host.ssh_user || 'root'}@${host.ssh_host}:${host.ssh_port}`}</span>
              {sys && (
                <span className="text-sky-400">
                  {sys.distro_name} {sys.distro_version} · {sys.oci_platform}
                </span>
              )}
              <span className="text-slate-500">
                显卡:{fmtTimeShort(telemetry?.fast_updated_at || null)} · 主机:{fmtTimeShort(telemetry?.medium_updated_at || null)} · 存储:{fmtTimeShort(telemetry?.slow_updated_at || null)}
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            onClick={onTogglePin}
            className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium transition ${
              isPinned
                ? 'border-sky-500/60 bg-sky-500/20 text-sky-300 hover:bg-sky-500/30'
                : 'border-slate-700 text-slate-300 hover:bg-slate-800'
            }`}
            title={isPinned ? '取消固定此卡片' : '固定到监控看板'}
          >
            {isPinned ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
            {isPinned ? '已固定' : '固定看板'}
          </button>
          <button
            onClick={() => onRefreshTiers(['fast', 'medium', 'slow'])}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
            title="立即刷新全部监控指标"
          >
            <Activity className="h-3.5 w-3.5 text-emerald-400" />
            刷新监控
          </button>
          <button
            onClick={onProbe}
            disabled={isProbing}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            title="重新探测系统、Docker 镜像与硬件"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isProbing ? 'animate-spin' : ''}`} />
            探测
          </button>
          {!isPinned && (
            <button
              onClick={onClose}
              className="rounded-md border border-slate-700 p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              title="关闭详情（停止该主机后台轮巡）"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {telemetry && Object.keys(telemetry.errors).length > 0 && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200 space-y-0.5">
          {Object.entries(telemetry.errors).map(([tier, msg]) => (
            <div key={tier}>
              [{tier}] 采集异常: {msg}
            </div>
          ))}
        </div>
      )}

      {/* Section 1: GPU / NPU Monitoring */}
      <div className="space-y-2.5">
        <div className="flex items-center justify-between text-xs font-medium text-slate-300">
          <span className="inline-flex items-center gap-1.5">
            <Cpu className="h-4 w-4 text-emerald-400" />
            GPU / NPU 实时监控 ({allDevices.length} 卡)
          </span>
          {activeXpus.length > 0 && (
            <span className="text-slate-400">
              {activeXpus.map((x) => `${x.vendor.toUpperCase()} Driver ${x.driver_version || '?'}`).join(' | ')}
            </span>
          )}
        </div>

        {activeXpus.length > 0 ? (
          <div className="grid gap-2.5 sm:grid-cols-2">
            {activeXpus.flatMap((xpu) =>
              xpu.devices.map((d) => {
                const vramPct = d.memory_total_mb > 0 ? Math.round((d.memory_used_mb / d.memory_total_mb) * 100) : 0
                const util = d.utilization_pct ?? 0
                const sparkKey = `${d.vendor}:${d.index}`
                const utilHist = history?.gpuUtil[sparkKey] || []
                return (
                  <div key={sparkKey} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-medium text-white truncate">
                        <span className="text-emerald-400 mr-1.5">#{d.index}</span>
                        {d.name}
                      </div>
                      <Sparkline data={utilHist} color="#10b981" />
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <div className="flex justify-between text-[11px] text-slate-400 mb-0.5">
                          <span>{d.vendor === 'ascend' ? 'AICore 利用率' : '算力利用率'}</span>
                          <span className="text-slate-200 font-medium">
                            {d.utilization_pct !== null ? `${d.utilization_pct}%` : '-'}
                          </span>
                        </div>
                        <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                          <div className="h-full bg-emerald-500 transition-all" style={{ width: `${Math.min(100, util)}%` }} />
                        </div>
                      </div>
                      <div>
                        <div className="flex justify-between text-[11px] text-slate-400 mb-0.5">
                          <span>显存 / HBM</span>
                          <span className="text-slate-200 font-medium">{vramPct}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                          <div
                            className={`h-full transition-all ${vramPct >= 90 ? 'bg-rose-500' : vramPct >= 75 ? 'bg-amber-500' : 'bg-sky-500'}`}
                            style={{ width: `${Math.min(100, vramPct)}%` }}
                          />
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400 pt-0.5">
                      <span>
                        {d.memory_used_mb} / {d.memory_total_mb} MB
                      </span>
                      <div className="flex items-center gap-2.5">
                        {d.temperature_c !== null && d.temperature_c !== undefined && (
                          <span className="inline-flex items-center gap-0.5 text-amber-300">
                            <Thermometer className="h-3 w-3" />
                            {d.temperature_c}°C
                          </span>
                        )}
                        {d.power_draw_w !== null && d.power_draw_w !== undefined && (
                          <span className="inline-flex items-center gap-0.5 text-sky-300">
                            <Zap className="h-3 w-3" />
                            {d.power_draw_w.toFixed(0)}
                            {d.power_limit_w ? `/${d.power_limit_w.toFixed(0)}` : ''}W
                          </span>
                        )}
                        {d.fan_speed_pct !== null && d.fan_speed_pct !== undefined && (
                          <span>Fan {d.fan_speed_pct.toFixed(0)}%</span>
                        )}
                        {d.health && <span className="text-emerald-400">{d.health}</span>}
                      </div>
                    </div>
                  </div>
                )
              }),
            )}
          </div>
        ) : (
          <div className="rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-2.5 text-xs text-slate-400">
            {sys?.os_family === 'macos'
              ? '当前为 macOS 环境（无独立 NVIDIA / 昇腾加速卡，适合纯 CPU 容器或作为远程集群控制端）。'
              : '未检测到可用的 NVIDIA GPU 或华为昇腾 NPU 设备。'}
          </div>
        )}
      </div>

      {/* Section 2: Compute Processes */}
      {activeXpus.length > 0 && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-300">
              <Terminal className="h-4 w-4 text-sky-400" />
              加速卡计算进程 ({filteredProcesses.length})
            </span>
            <div className="flex flex-wrap items-center gap-1">
              <button
                onClick={() => setDeviceFilter('all')}
                className={`rounded px-2 py-0.5 text-[11px] ${
                  deviceFilter === 'all' ? 'bg-sky-600 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                }`}
              >
                全部
              </button>
              {allDevices.map((d) => {
                const key = `${d.vendor}:${d.index}`
                return (
                  <button
                    key={key}
                    onClick={() => setDeviceFilter(key)}
                    className={`rounded px-2 py-0.5 text-[11px] ${
                      deviceFilter === key ? 'bg-sky-600 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                    }`}
                  >
                    #{d.index}
                  </button>
                )
              })}
            </div>
          </div>

          {filteredProcesses.length === 0 ? (
            <div className="rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-2.5 text-xs text-slate-500">
              当前无占用 GPU / NPU 的计算进程。
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-slate-900/80 text-[11px] text-slate-400">
                  <tr>
                    <th className="px-2.5 py-2">卡号</th>
                    <th className="px-2.5 py-2">PID</th>
                    <th className="px-2.5 py-2">用户名</th>
                    <th className="px-2.5 py-2">显存占用</th>
                    <th className="px-2.5 py-2">运行时长</th>
                    <th className="px-2.5 py-2">启动命令</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {filteredProcesses.map((p) => {
                    const isExp = expandedPid === p.pid
                    return (
                      <tr key={`${p.vendor}-${p.device_index}-${p.pid}`} className="hover:bg-slate-900/60 align-top">
                        <td className="px-2.5 py-2 font-mono text-emerald-400 whitespace-nowrap">
                          #{p.device_index}
                        </td>
                        <td className="px-2.5 py-2 font-mono text-slate-200 whitespace-nowrap">{p.pid}</td>
                        <td className="px-2.5 py-2 text-slate-300 whitespace-nowrap">
                          {p.user || '-'}
                          {p.container_hint && (
                            <span className="ml-1.5 rounded bg-indigo-500/20 px-1 py-0.5 text-[10px] font-mono text-indigo-300">
                              ctr:{p.container_hint.slice(0, 8)}
                            </span>
                          )}
                        </td>
                        <td className="px-2.5 py-2 text-sky-300 font-medium whitespace-nowrap">
                          {p.memory_used_mb} MB
                        </td>
                        <td className="px-2.5 py-2 font-mono text-slate-300 whitespace-nowrap">
                          {p.elapsed_str || (p.elapsed_seconds > 0 ? fmtUptime(p.elapsed_seconds) : '-')}
                        </td>
                        <td className="px-2.5 py-2 max-w-md">
                          <div className="flex items-start gap-1.5">
                            <button
                              onClick={() => setExpandedPid(isExp ? null : p.pid)}
                              className={`text-left font-mono text-[11px] text-slate-200 hover:text-white ${
                                isExp ? 'whitespace-pre-wrap break-all' : 'line-clamp-1'
                              }`}
                              title="点击展开/收起完整命令"
                            >
                              {p.command || p.process_name || '-'}
                            </button>
                            <button
                              onClick={() => void copyCommand(p.pid, p.command || p.process_name)}
                              className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white"
                              title="复制启动命令"
                            >
                              {copiedPid === p.pid ? (
                                <Check className="h-3.5 w-3.5 text-emerald-400" />
                              ) : (
                                <Copy className="h-3.5 w-3.5" />
                              )}
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Section 3: Host Compute & Network Resources */}
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs font-medium text-slate-300">
          <span className="inline-flex items-center gap-1.5">
            <Activity className="h-4 w-4 text-sky-400" />
            主机资源监控
          </span>
          <span className="text-slate-400">
            Uptime: {hr ? fmtUptime(hr.uptime_seconds) : '-'}
            {dk?.daemon_running ? ` · Docker 运行中容器: ${hr?.running_containers_count ?? '-'}` : ''}
          </span>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5">
            <div className="flex items-center justify-between text-slate-400">
              <span>CPU 使用率</span>
              <Sparkline data={history?.cpu || []} color="#38bdf8" />
            </div>
            <div className="text-base font-semibold text-white">
              {hr?.cpu_usage_pct !== null && hr?.cpu_usage_pct !== undefined ? `${hr.cpu_usage_pct}%` : '-'}
              <span className="ml-1.5 text-xs font-normal text-slate-400">
                ({hr?.cpu_cores || sys?.cpu_cores || 0} 核)
              </span>
            </div>
            <div className="text-[11px] text-slate-400">
              Load: {hr?.load_1m?.toFixed(2) ?? '-'} / {hr?.load_5m?.toFixed(2) ?? '-'} /{' '}
              {hr?.load_15m?.toFixed(2) ?? '-'}
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5">
            <div className="flex justify-between text-slate-400">
              <span>物理内存</span>
              <span className="text-slate-200">{memPct}%</span>
            </div>
            <div className="text-sm font-semibold text-white">
              {fmtBytes(memUsed)} / {fmtBytes(memTotal)}
            </div>
            <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
              <div className="h-full bg-sky-500 transition-all" style={{ width: `${Math.min(100, memPct)}%` }} />
            </div>
            <div className="text-[11px] text-slate-400">
              可用 {fmtBytes(hr?.memory_available_bytes || sys?.memory_available_bytes || 0)}
              {hr?.memory_cached_bytes ? ` · 缓存 ${fmtBytes(hr.memory_cached_bytes)}` : ''}
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5">
            <div className="flex justify-between text-slate-400">
              <span>Swap 交换区</span>
              <span className="text-slate-200">{swapTotal > 0 ? `${swapPct}%` : '-'}</span>
            </div>
            <div className="text-sm font-semibold text-white">
              {swapTotal > 0 ? `${fmtBytes(swapUsed)} / ${fmtBytes(swapTotal)}` : '未启用 / 0 B'}
            </div>
            <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
              <div className="h-full bg-indigo-500 transition-all" style={{ width: `${Math.min(100, swapPct)}%` }} />
            </div>
            <div className="text-[11px] text-slate-400">Docker: {dk?.daemon_running ? `v${dk.version}` : '未运行'}</div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5">
            <div className="flex items-center justify-between text-slate-400">
              <span>网络实时吞吐</span>
              <Network className="h-3.5 w-3.5 text-slate-500" />
            </div>
            <div className="text-xs font-medium text-emerald-300">↓ Rx: {fmtRate(hr?.net_rx_bps)}</div>
            <div className="text-xs font-medium text-sky-300">↑ Tx: {fmtRate(hr?.net_tx_bps)}</div>
            <div className="text-[11px] text-slate-500">基于物理网卡采样差值</div>
          </div>
        </div>
      </div>

      {/* Section 4: Storage (Local + NFS/BeeGFS) & SSH */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Storage */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-300">
              <HardDrive className="h-4 w-4 text-sky-400" />
              磁盘与网络存储 (NFS / BeeGFS)
            </span>
            <button
              onClick={() => onRefreshTiers(['slow'])}
              className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="h-3 w-3" />
              刷新存储
            </button>
          </div>

          <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
            {localMounts.length === 0 && netMounts.length === 0 && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-2.5 text-xs text-slate-500">
                正在采集磁盘与网络存储挂载信息...
              </div>
            )}
            {netMounts.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-medium text-indigo-300">网络 / 并行存储 ({netMounts.length})</div>
                {netMounts.map((m) => (
                  <StorageRow key={m.mount_point} m={m} />
                ))}
              </div>
            )}
            {localMounts.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-medium text-slate-400">本地磁盘分区 ({localMounts.length})</div>
                {localMounts.map((m) => (
                  <StorageRow key={m.mount_point} m={m} />
                ))}
              </div>
            )}
          </div>
        </div>

        {/* SSH & Sessions */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-300">
              <Wifi className="h-4 w-4 text-emerald-400" />
              SSH 连接与会话状态
            </span>
            {ssh && !host.is_local && (
              <span className="text-[11px] text-slate-400">
                RTT: {ssh.rtt_ms !== null ? `${ssh.rtt_ms} ms` : '-'}
              </span>
            )}
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-2.5 text-xs">
            <div className="grid grid-cols-2 gap-2 text-[11px]">
              <div>
                <span className="text-slate-400">连接端点：</span>
                <span className="text-slate-200 font-mono">
                  {host.is_local ? 'local' : `${host.ssh_user || 'root'}@${host.ssh_host}:${host.ssh_port}`}
                </span>
              </div>
              <div>
                <span className="text-slate-400">跳板机：</span>
                <span className="text-slate-200 font-mono">{host.ssh_proxy_jump || '直连'}</span>
              </div>
              <div>
                <span className="text-slate-400">上传目录：</span>
                <span className="text-slate-200 font-mono">{host.remote_image_upload_dir || '(继承全局)'}</span>
              </div>
              <div>
                <span className="text-slate-400">sudo docker：</span>
                <span className="text-slate-200">{host.use_sudo_docker ? '开启' : '否'}</span>
              </div>
            </div>

            <div className="border-t border-slate-800/80 pt-2">
              <div className="text-[11px] text-slate-400 mb-1">
                当前活跃登录会话 ({ssh?.active_sessions.length ?? 0})
              </div>
              {ssh && ssh.active_sessions.length > 0 ? (
                <div className="space-y-1 max-h-24 overflow-y-auto">
                  {ssh.active_sessions.map((s, i) => (
                    <div key={`${s.user}-${s.tty}-${i}`} className="flex items-center justify-between text-[11px] font-mono">
                      <span className="text-slate-200">
                        {s.user} <span className="text-slate-500">({s.tty})</span>
                      </span>
                      <span className="text-slate-400">
                        {s.from_host || 'local'} · {s.login_at}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-[11px] text-slate-500">无活跃交互会话</div>
              )}
            </div>

            {ssh && ssh.active_tunnels.length > 0 && (
              <div className="border-t border-slate-800/80 pt-2">
                <div className="text-[11px] text-slate-400 mb-1">
                  活跃 SSH 端口隧道 ({ssh.active_tunnels.length})
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {ssh.active_tunnels.map((t) => (
                    <span
                      key={t.tunnel_id}
                      className="rounded bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] text-emerald-300"
                    >
                      127.0.0.1:{t.local_port} → :{t.remote_port}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
