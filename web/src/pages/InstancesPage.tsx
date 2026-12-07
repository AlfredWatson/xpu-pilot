import { useEffect, useRef, useState } from 'react'
import { Download, Link2, Play, RefreshCw, RotateCw, Square, Terminal, Trash2 } from 'lucide-react'
import { api, ManagedInstance } from '../api/client'

export function InstancesPage() {
  const [items, setItems] = useState<ManagedInstance[]>([])
  const [tunnels, setTunnels] = useState<{ tunnel_id: string; instance_id: string; local_url: string }[]>([])
  const [logTarget, setLogTarget] = useState<ManagedInstance | null>(null)
  const [logLines, setLogLines] = useState<string[]>([])
  const wsRef = useRef<WebSocket | null>(null)

  const refresh = async () => {
    const [list, tuns] = await Promise.all([api.listContainers(), api.listTunnels()])
    setItems(list)
    setTunnels(tuns)
  }

  useEffect(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), 5000)
    return () => clearInterval(timer)
  }, [])

  const openLogs = (inst: ManagedInstance) => {
    if (wsRef.current) wsRef.current.close()
    setLogTarget(inst)
    setLogLines([])
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/api/containers/ws/${inst.id}/logs?tail=200`)
    ws.onmessage = (ev) => {
      setLogLines((prev) => [...prev.slice(-800), ev.data])
    }
    wsRef.current = ws
  }

  const closeLogs = () => {
    if (wsRef.current) wsRef.current.close()
    wsRef.current = null
    setLogTarget(null)
  }

  const statusBadge = (s: string) => {
    if (s === 'ready') return 'bg-emerald-500/20 text-emerald-300'
    if (s === 'loading' || s === 'starting') return 'bg-amber-500/20 text-amber-300'
    if (s === 'stopped') return 'bg-slate-700 text-slate-300'
    return 'bg-rose-500/20 text-rose-300'
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-white">模型容器与服务实例</h1>
          <p className="text-sm text-slate-400">实时感知服务就绪度、管理 stop/restart/delete（删除前自动归档日志）及 SSH 隧道</p>
        </div>
        <button
          onClick={refresh}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-200"
        >
          <RefreshCw className="h-4 w-4" />
          刷新状态
        </button>
      </div>

      <div className="space-y-3">
        {items.length === 0 && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-sm text-slate-500">
            暂无受管容器记录，请前往「模型启动配置」发起部署。
          </div>
        )}
        {items.map((inst) => {
          const tun = tunnels.find((t) => t.instance_id === inst.id)
          return (
            <div key={inst.id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-white">{inst.container_name}</span>
                    <span className={`rounded px-2 py-0.5 text-xs font-medium ${statusBadge(inst.service_status)}`}>
                      服务: {inst.service_status}
                    </span>
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                      容器: {inst.container_status}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-slate-400">
                    模型: {inst.model_id} ({inst.platform_key}/{inst.profile_name}) · 主机: {inst.host_id} · 端口:{' '}
                    {inst.host_port || '-'} → {inst.container_port || '-'} · 卡号: [{inst.device_ids.join(',')}]
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {inst.container_status === 'running' ? (
                    <button
                      onClick={async () => {
                        await api.stopContainer(inst.id)
                        await refresh()
                      }}
                      className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                    >
                      <Square className="h-3.5 w-3.5 text-amber-400" />
                      Stop
                    </button>
                  ) : (
                    inst.container_status !== 'removed' && (
                      <button
                        onClick={async () => {
                          await api.startContainer(inst.id)
                          await refresh()
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                      >
                        <Play className="h-3.5 w-3.5 text-emerald-400" />
                        Start
                      </button>
                    )
                  )}
                  {inst.container_status !== 'removed' && (
                    <>
                      <button
                        onClick={async () => {
                          await api.restartContainer(inst.id)
                          await refresh()
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                      >
                        <RotateCw className="h-3.5 w-3.5 text-sky-400" />
                        Restart
                      </button>
                      {inst.host_id !== 'local' && inst.host_port && (
                        <button
                          onClick={async () => {
                            if (tun) {
                              await api.closeTunnel(tun.tunnel_id)
                            } else {
                              await api.openTunnel(inst.id)
                            }
                            await refresh()
                          }}
                          className={`inline-flex items-center gap-1 rounded border px-2.5 py-1.5 ${
                            tun
                              ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300'
                              : 'border-slate-700 text-slate-200 hover:bg-slate-800'
                          }`}
                        >
                          <Link2 className="h-3.5 w-3.5" />
                          {tun ? `隧道 ${tun.local_url}` : '开启 SSH 隧道'}
                        </button>
                      )}
                    </>
                  )}
                  <button
                    onClick={() => openLogs(inst)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                  >
                    <Terminal className="h-3.5 w-3.5" />
                    日志
                  </button>
                  <a
                    href={`/api/containers/${inst.id}/logs/export`}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" />
                    导出
                  </a>
                  {inst.container_status !== 'removed' && (
                    <button
                      onClick={async () => {
                        await api.deleteContainer(inst.id)
                        await refresh()
                      }}
                      className="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2.5 py-1.5 text-rose-300 hover:bg-rose-950/50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Delete
                    </button>
                  )}
                </div>
              </div>
              {inst.archived_log_path && (
                <div className="text-xs text-slate-500 font-mono">已归档日志: {inst.archived_log_path}</div>
              )}
            </div>
          )
        })}
      </div>

      {logTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-4xl rounded-xl border border-slate-700 bg-slate-950 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-white">容器日志 — {logTarget.container_name}</span>
              <button onClick={closeLogs} className="rounded bg-slate-800 px-3 py-1 text-xs text-slate-200">
                关闭
              </button>
            </div>
            <pre className="h-96 overflow-auto rounded-lg bg-black p-3 font-mono text-xs text-slate-200 whitespace-pre-wrap">
              {logLines.join('\n') || '等待日志输出...'}
            </pre>
          </div>
        </div>
      )}
    </div>
  )
}
