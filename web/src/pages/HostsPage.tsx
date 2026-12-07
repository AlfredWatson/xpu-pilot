import { useEffect, useState } from 'react'
import { Plus, RefreshCw, Server, Terminal, Trash2, Upload } from 'lucide-react'
import { api, HostItem, SSHCandidate } from '../api/client'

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
          <h1 className="text-xl font-semibold text-white">节点与算力大盘</h1>
          <p className="text-sm text-slate-400">自动探测本机与 SSH 服务器 OS（含银河麒麟）、架构、Docker 及 NVIDIA/昇腾算力卡</p>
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

      <div className="grid gap-4 lg:grid-cols-2">
        {hosts.map((h) => {
          const snap = h.probe_snapshot
          const sys = snap?.system
          const dk = snap?.docker
          const activeXpus = (snap?.xpu_summaries || []).filter((x) => x.available)
          return (
            <div key={h.id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-slate-800 p-2.5">
                    <Server className="h-5 w-5 text-sky-400" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-white">{h.name}</span>
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                        {h.is_local ? '本机' : h.source === 'ssh_config' ? 'SSH Config' : 'SSH 手动'}
                      </span>
                      {h.offline_mode && (
                        <span className="rounded bg-amber-500/20 px-2 py-0.5 text-xs text-amber-300">纯内网离线</span>
                      )}
                    </div>
                    <p className="text-xs text-slate-400 mt-0.5">
                      {h.is_local ? 'Local Executor' : `${h.ssh_user || 'root'}@${h.ssh_host}:${h.ssh_port}`}
                      {h.ssh_proxy_jump ? ` (Jump: ${h.ssh_proxy_jump})` : ''}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => handleProbe(h.id)}
                    disabled={probingId === h.id || loading}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${probingId === h.id ? 'animate-spin' : ''}`} />
                    探测
                  </button>
                  {!h.is_local && (
                    <button
                      onClick={async () => {
                        await api.deleteHost(h.id)
                        await refresh()
                      }}
                      className="rounded-md border border-slate-800 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>

              {h.last_error && (
                <p className="text-xs text-rose-400 bg-rose-950/30 rounded p-2">{h.last_error}</p>
              )}

              {sys ? (
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="rounded-lg bg-slate-950/60 p-3 border border-slate-800/80">
                    <div className="text-slate-400">操作系统 & 架构</div>
                    <div className="mt-1 font-medium text-slate-100">
                      {sys.distro_name} {sys.distro_version}
                    </div>
                    <div className="text-sky-400 mt-0.5">{sys.oci_platform} ({sys.cpu_cores} vCPU)</div>
                  </div>
                  <div className="rounded-lg bg-slate-950/60 p-3 border border-slate-800/80">
                    <div className="text-slate-400">Docker 环境</div>
                    <div className="mt-1 font-medium text-slate-100">
                      {dk?.daemon_running ? `运行中 (v${dk.version})` : '未运行 / 未安装'}
                    </div>
                    <div className="text-slate-400 mt-0.5">
                      镜像数: {dk?.images.length ?? 0} | 运行时: {dk?.runtimes.join(', ') || '-'}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="text-xs text-slate-500 italic">尚未探测，点击右上角「探测」获取环境信息。</div>
              )}

              {activeXpus.length > 0 && (
                <div className="space-y-2">
                  {activeXpus.map((xpu) => (
                    <div key={xpu.vendor} className="rounded-lg border border-slate-800 bg-slate-950/50 p-3">
                      <div className="flex items-center justify-between text-xs mb-2">
                        <span className="font-medium uppercase text-emerald-400">
                          {xpu.vendor} ({xpu.devices.length} 卡) — Driver {xpu.driver_version || '?'}
                        </span>
                        <span className={xpu.runtime_ready ? 'text-emerald-400' : 'text-amber-400'}>
                          {xpu.runtime_ready ? `Runtime: ${xpu.runtime_name}` : '无专用 Runtime (将使用设备挂载)'}
                        </span>
                      </div>
                      <div className="space-y-1.5">
                        {xpu.devices.map((d) => {
                          const pct = d.memory_total_mb > 0 ? Math.round((d.memory_used_mb / d.memory_total_mb) * 100) : 0
                          return (
                            <div key={d.index} className="text-xs">
                              <div className="flex justify-between text-slate-300">
                                <span>
                                  #{d.index} {d.name}
                                </span>
                                <span>
                                  {d.memory_used_mb} / {d.memory_total_mb} MB ({pct}%)
                                </span>
                              </div>
                              <div className="mt-1 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                                <div className="h-full bg-emerald-500" style={{ width: `${pct}%` }} />
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {!h.is_local && (
                <div className="flex items-center justify-between text-xs text-slate-400 pt-1 border-t border-slate-800">
                  <span>上传目录: {h.remote_image_upload_dir || '(继承全局)'}</span>
                  <span>
                    load后删包:{' '}
                    {h.remote_cleanup_image_archive === null
                      ? '继承全局'
                      : h.remote_cleanup_image_archive
                        ? '是'
                        : '否'}
                  </span>
                </div>
              )}
            </div>
          )
        })}
      </div>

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
