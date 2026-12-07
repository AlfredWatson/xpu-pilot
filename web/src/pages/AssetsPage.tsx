import { useEffect, useState } from 'react'
import { Download, HardDrive, Layers, RefreshCw, Send, Trash2 } from 'lucide-react'
import { api, HostItem } from '../api/client'

export function AssetsPage() {
  const [tab, setTab] = useState<'images' | 'models'>('images')
  const [hosts, setHosts] = useState<HostItem[]>([])
  const [selectedHost, setSelectedHost] = useState<string>('local')
  const [cachedArchives, setCachedArchives] = useState<{ filename: string; size_bytes: number }[]>([])
  const [hostModels, setHostModels] = useState<{ name: string; full_path: string; size_bytes: number }[]>([])
  const [localModels, setLocalModels] = useState<{ name: string; path: string; size_bytes: number }[]>([])
  const [dlForm, setDlForm] = useState({ hub: 'modelscope', repo_id: '', dir_name: '' })
  const [msg, setMsg] = useState<string | null>(null)

  const loadAll = async () => {
    const [h, cache, lModels] = await Promise.all([
      api.listHosts(),
      api.listCachedImages(),
      api.listLocalCachedModels(),
    ])
    setHosts(h)
    setCachedArchives(cache)
    setLocalModels(lModels)
  }

  useEffect(() => {
    void loadAll()
  }, [])

  useEffect(() => {
    if (!selectedHost) return
    void api.scanHostModels(selectedHost).then(setHostModels).catch(() => setHostModels([]))
  }, [selectedHost])

  const activeHost = hosts.find((h) => h.id === selectedHost)
  const images = activeHost?.probe_snapshot?.docker.images || []

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">基础环境镜像与模型权重库</h1>
          <p className="text-sm text-slate-400">识别推理镜像、手动标记私有镜像、管理本地 ./resources 缓存与权重分发</p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={selectedHost}
            onChange={(e) => setSelectedHost(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          >
            {hosts.map((h) => (
              <option key={h.id} value={h.id}>
                主机: {h.name}
              </option>
            ))}
          </select>
          <button
            onClick={loadAll}
            className="rounded-lg border border-slate-700 bg-slate-800 p-2 text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-lg border border-sky-500/40 bg-sky-950/40 px-4 py-2 text-sm text-sky-200">{msg}</div>
      )}

      <div className="flex gap-2 border-b border-slate-800 pb-2">
        <button
          onClick={() => setTab('images')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
            tab === 'images' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-white'
          }`}
        >
          <Layers className="h-4 w-4" />
          Docker 基础环境镜像 & 跨架构缓存
        </button>
        <button
          onClick={() => setTab('models')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
            tab === 'models' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-white'
          }`}
        >
          <HardDrive className="h-4 w-4" />
          模型权重目录 & Hub 拉取分发
        </button>
      </div>

      {tab === 'images' ? (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-800 text-sm font-medium text-white">
              宿主机镜像列表 ({images.length}) — 支持手动标记私有镜像引擎类型
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950/60 text-slate-400">
                  <tr>
                    <th className="px-4 py-2.5">镜像名称</th>
                    <th className="px-4 py-2.5">大小</th>
                    <th className="px-4 py-2.5">自动识别</th>
                    <th className="px-4 py-2.5">手动标记引擎</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {images.map((img) => (
                    <tr key={img.full_ref} className="hover:bg-slate-800/30">
                      <td className="px-4 py-2.5 font-mono text-slate-200">{img.full_ref}</td>
                      <td className="px-4 py-2.5 text-slate-400">{img.size}</td>
                      <td className="px-4 py-2.5">
                        {img.detected_engine ? (
                          <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-300">
                            {img.detected_engine}
                          </span>
                        ) : (
                          <span className="text-slate-500">-</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <select
                          value={img.manual_engine || ''}
                          onChange={async (e) => {
                            await api.tagImage(selectedHost, img.full_ref, e.target.value || null)
                            await api.probeHost(selectedHost)
                            await loadAll()
                          }}
                          className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200"
                        >
                          <option value="">(不覆盖)</option>
                          <option value="vllm">vllm</option>
                          <option value="vllm-ascend">vllm-ascend</option>
                          <option value="sglang">sglang</option>
                          <option value="mindie">mindie</option>
                          <option value="llama.cpp">llama.cpp</option>
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="text-sm font-medium text-white">本机 ./resources/images 跨平台归档缓存 ({cachedArchives.length})</div>
            {cachedArchives.length === 0 ? (
              <p className="text-xs text-slate-500">暂无缓存压缩包。</p>
            ) : (
              <div className="space-y-2">
                {cachedArchives.map((a) => (
                  <div key={a.filename} className="flex items-center justify-between rounded-lg bg-slate-950/60 px-3 py-2 text-xs">
                    <span className="font-mono text-slate-200">{a.filename}</span>
                    <div className="flex items-center gap-3">
                      <span className="text-slate-400">{(a.size_bytes / 1024 ** 3).toFixed(2)} GB</span>
                      <button
                        onClick={async () => {
                          await api.deleteCachedImage(a.filename)
                          await loadAll()
                        }}
                        className="text-rose-400 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="text-sm font-medium text-white">从 ModelScope / HuggingFace 拉取权重到本机缓存</div>
            <div className="grid gap-3 md:grid-cols-4 text-sm">
              <select
                value={dlForm.hub}
                onChange={(e) => setDlForm({ ...dlForm, hub: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="modelscope">ModelScope</option>
                <option value="huggingface">HuggingFace</option>
              </select>
              <input
                placeholder="Repo ID (如 Qwen/Qwen2.5-7B-Instruct)"
                value={dlForm.repo_id}
                onChange={(e) => setDlForm({ ...dlForm, repo_id: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <input
                placeholder="保存目录名 (如 Qwen2.5-7B-Instruct)"
                value={dlForm.dir_name}
                onChange={(e) => setDlForm({ ...dlForm, dir_name: e.target.value })}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
              <button
                onClick={async () => {
                  const res = await api.downloadModel(dlForm.hub, dlForm.repo_id, dlForm.dir_name)
                  setMsg(`已提交下载任务 ${res.task_id}，可在底部任务栏查看实时进度。`)
                }}
                disabled={!dlForm.repo_id || !dlForm.dir_name}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 font-medium text-white disabled:opacity-50"
              >
                <Download className="h-4 w-4" />
                拉取权重
              </button>
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
              <div className="text-sm font-medium text-white">主机 {activeHost?.name} 已扫描模型 ({hostModels.length})</div>
              {hostModels.map((m) => (
                <div key={m.full_path} className="flex justify-between rounded bg-slate-950/60 px-3 py-2 text-xs">
                  <div>
                    <div className="font-medium text-slate-200">{m.name}</div>
                    <div className="text-slate-500 font-mono">{m.full_path}</div>
                  </div>
                  <span className="text-slate-400">{(m.size_bytes / 1024 ** 3).toFixed(2)} GB</span>
                </div>
              ))}
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
              <div className="text-sm font-medium text-white">本机 ./resources/models 缓存 ({localModels.length})</div>
              {localModels.map((m) => (
                <div key={m.name} className="flex items-center justify-between rounded bg-slate-950/60 px-3 py-2 text-xs">
                  <div>
                    <div className="font-medium text-slate-200">{m.name}</div>
                    <div className="text-slate-500">{(m.size_bytes / 1024 ** 3).toFixed(2)} GB</div>
                  </div>
                  {selectedHost !== 'local' && (
                    <button
                      onClick={async () => {
                        const r = await api.syncModel(m.name, selectedHost)
                        setMsg(`已提交断点同步任务 ${r.task_id} -> ${activeHost?.name}`)
                      }}
                      className="inline-flex items-center gap-1 rounded bg-slate-800 px-2.5 py-1 text-sky-400 hover:bg-slate-700"
                    >
                      <Send className="h-3 w-3" />
                      同步到 {activeHost?.name}
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
