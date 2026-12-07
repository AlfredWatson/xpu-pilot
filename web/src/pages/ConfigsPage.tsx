import { useEffect, useState } from 'react'
import { Code2, Play, Plus, Save, Terminal } from 'lucide-react'
import { api, HostItem, ModelConfigItem } from '../api/client'

const DEFAULT_TEMPLATE = `model_id: qwen2.5-7b-instruct
display_name: Qwen2.5-7B-Instruct
source:
  modelscope_repo: Qwen/Qwen2.5-7B-Instruct
  huggingface_repo: Qwen/Qwen2.5-7B-Instruct
  default_dir_name: Qwen2.5-7B-Instruct

platforms:
  linux-nvidia:
    defaults:
      engine: vllm
      image: vllm/vllm-openai:v0.7.3
      container_model_path: /models/Qwen2.5-7B-Instruct
      shm_size: 16g
    profiles:
      single-gpu:
        description: 单卡标准推理配置
        device_ids: [0]
        host_port: 8000
        container_port: 8000
        serve_args:
          - --model=/models/Qwen2.5-7B-Instruct
          - --served-model-name=qwen2.5-7b
          - --max-model-len=32768
`

export function ConfigsPage({ onLaunched }: { onLaunched: () => void }) {
  const [configs, setConfigs] = useState<ModelConfigItem[]>([])
  const [hosts, setHosts] = useState<HostItem[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [rawYaml, setRawYaml] = useState<string>('')
  const [mode, setMode] = useState<'visual' | 'yaml'>('visual')
  const [launchModal, setLaunchModal] = useState<{
    model_id: string
    platform_key: string
    profile_name: string
    device_ids: string
    host_port: number
  } | null>(null)
  const [targetHost, setTargetHost] = useState<string>('local')
  const [previewCmd, setPreviewCmd] = useState<string>('')
  const [preflight, setPreflight] = useState<{
    ok: boolean
    blocking_errors: string[]
    warnings: string[]
  } | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  const refresh = async () => {
    const [cfgs, hs] = await Promise.all([api.listConfigs(), api.listHosts()])
    setConfigs(cfgs)
    setHosts(hs)
    if (cfgs.length > 0 && !selectedId) {
      setSelectedId(cfgs[0].model_id)
    }
  }

  useEffect(() => {
    void refresh()
  }, [])

  useEffect(() => {
    if (!selectedId) return
    void api.getConfig(selectedId).then((r) => setRawYaml(r.raw_yaml)).catch(() => {})
  }, [selectedId])

  const activeCfg = configs.find((c) => c.model_id === selectedId)

  const runPreviewAndPreflight = async (
    lm: NonNullable<typeof launchModal>,
    hostId: string,
  ) => {
    const devIds = lm.device_ids
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .map(Number)
    const body = {
      host_id: hostId,
      model_id: lm.model_id,
      platform_key: lm.platform_key,
      profile_name: lm.profile_name,
      override_device_ids: devIds,
      override_host_port: lm.host_port,
    }
    const [pv, pf] = await Promise.all([api.previewLaunch(body), api.preflightLaunch(body)])
    setPreviewCmd(pv.command)
    setPreflight(pf)
  }

  const createNewModel = async () => {
    const modelId = window.prompt('请输入新模型 ID (如 qwen2.5-7b-instruct):', 'qwen2.5-7b-instruct')
    if (!modelId) return
    const yamlText = DEFAULT_TEMPLATE.replace(/qwen2\.5-7b-instruct/g, modelId)
    await api.saveRawYAML(modelId, yamlText)
    setSelectedId(modelId)
    await refresh()
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">模型启动配置 (多平台 · 多 Profile)</h1>
          <p className="text-sm text-slate-400">配置文件与 ./configs/models/*.yaml 双向同步，支持同模型多套启动参数</p>
        </div>
        <button
          onClick={createNewModel}
          className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-sm font-medium text-white hover:bg-sky-500"
        >
          <Plus className="h-4 w-4" />
          新建模型 YAML
        </button>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-4 py-2 text-sm text-emerald-200">
          {msg}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 space-y-1.5">
          <div className="px-2 py-1 text-xs font-semibold uppercase text-slate-400">已配置模型</div>
          {configs.length === 0 && <div className="px-2 py-3 text-xs text-slate-500">暂无配置，点击右上角新建。</div>}
          {configs.map((c) => (
            <button
              key={c.model_id}
              onClick={() => setSelectedId(c.model_id)}
              className={`w-full rounded-lg px-3 py-2 text-left text-sm ${
                selectedId === c.model_id ? 'bg-sky-600/20 text-sky-300 border border-sky-500/40' : 'text-slate-300 hover:bg-slate-800'
              }`}
            >
              <div className="font-medium">{c.display_name}</div>
              <div className="text-xs text-slate-500">{c.model_id}</div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          {activeCfg ? (
            <>
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div>
                  <h2 className="font-semibold text-white">{activeCfg.display_name}</h2>
                  <p className="text-xs text-slate-400">权重目录名: {activeCfg.source.default_dir_name}</p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setMode(mode === 'visual' ? 'yaml' : 'visual')}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
                  >
                    <Code2 className="h-3.5 w-3.5" />
                    {mode === 'visual' ? '切换 YAML 源码' : '切换可视化视图'}
                  </button>
                </div>
              </div>

              {mode === 'yaml' ? (
                <div className="space-y-3">
                  <textarea
                    value={rawYaml}
                    onChange={(e) => setRawYaml(e.target.value)}
                    rows={18}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
                  />
                  <div className="flex justify-end">
                    <button
                      onClick={async () => {
                        await api.saveRawYAML(activeCfg.model_id, rawYaml)
                        await refresh()
                        setMsg('YAML 配置已校验并保存。')
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white"
                    >
                      <Save className="h-4 w-4" />
                      保存 YAML
                    </button>
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  {Object.entries(activeCfg.platforms).map(([platKey, platVal]) => (
                    <div key={platKey} className="rounded-lg border border-slate-800 bg-slate-950/50 p-4 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-sky-400 text-sm">{platKey}</span>
                        <span className="text-xs text-slate-400 font-mono">
                          默认镜像: {platVal.defaults.image} ({platVal.defaults.engine})
                        </span>
                      </div>
                      <div className="grid gap-3 md:grid-cols-2">
                        {Object.entries(platVal.profiles).map(([profName, prof]) => (
                          <div
                            key={profName}
                            className="rounded-lg border border-slate-800 bg-slate-900 p-3.5 flex flex-col justify-between gap-3"
                          >
                            <div>
                              <div className="flex items-center justify-between">
                                <span className="font-medium text-white text-sm">{profName}</span>
                                <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                                  {prof.engine || platVal.defaults.engine}
                                </span>
                              </div>
                              <p className="text-xs text-slate-400 mt-1">{prof.description || '无描述'}</p>
                              <div className="mt-2 text-xs text-slate-300 space-y-0.5">
                                <div>卡号: [{prof.device_ids.join(', ')}]</div>
                                <div>端口: {prof.host_port} → {prof.container_port}</div>
                              </div>
                            </div>
                            <button
                              onClick={() => {
                                const modal = {
                                  model_id: activeCfg.model_id,
                                  platform_key: platKey,
                                  profile_name: profName,
                                  device_ids: prof.device_ids.join(','),
                                  host_port: prof.host_port,
                                }
                                setLaunchModal(modal)
                                void runPreviewAndPreflight(modal, targetHost)
                              }}
                              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
                            >
                              <Play className="h-3.5 w-3.5" />
                              选择主机并启动
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="text-sm text-slate-500">请从左侧选择一个模型配置。</div>
          )}
        </div>
      </div>

      {launchModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-2xl rounded-xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex items-center gap-2 font-semibold text-white">
              <Terminal className="h-4 w-4 text-emerald-400" />
              启动 {launchModal.model_id} / {launchModal.platform_key} / {launchModal.profile_name}
            </div>

            <div className="grid grid-cols-3 gap-3 text-sm">
              <div>
                <label className="text-xs text-slate-400">目标主机</label>
                <select
                  value={targetHost}
                  onChange={(e) => {
                    setTargetHost(e.target.value)
                    void runPreviewAndPreflight(launchModal, e.target.value)
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  {hosts.map((h) => (
                    <option key={h.id} value={h.id}>
                      {h.name} ({h.is_local ? '本机' : h.ssh_host})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-400">临时覆盖卡号 (逗号分隔)</label>
                <input
                  value={launchModal.device_ids}
                  onChange={(e) => {
                    const next = { ...launchModal, device_ids: e.target.value }
                    setLaunchModal(next)
                    void runPreviewAndPreflight(next, targetHost)
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-400">临时覆盖宿主机端口</label>
                <input
                  type="number"
                  value={launchModal.host_port}
                  onChange={(e) => {
                    const next = { ...launchModal, host_port: Number(e.target.value) }
                    setLaunchModal(next)
                    void runPreviewAndPreflight(next, targetHost)
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </div>
            </div>

            {preflight && (
              <div className="space-y-1.5 text-xs">
                {preflight.blocking_errors.map((err) => (
                  <div key={err} className="rounded bg-rose-950/60 border border-rose-500/40 px-3 py-2 text-rose-200">
                    阻断: {err}
                  </div>
                ))}
                {preflight.warnings.map((w) => (
                  <div key={w} className="rounded bg-amber-950/50 border border-amber-500/30 px-3 py-2 text-amber-200">
                    提示: {w}
                  </div>
                ))}
              </div>
            )}

            <div>
              <div className="text-xs text-slate-400 mb-1">将执行的 Docker 启动命令预览：</div>
              <pre className="max-h-36 overflow-auto rounded-lg bg-slate-950 p-3 text-xs text-emerald-300 font-mono whitespace-pre-wrap">
                {previewCmd}
              </pre>
            </div>

            <div className="flex justify-end gap-2">
              <button
                onClick={() => setLaunchModal(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300"
              >
                取消
              </button>
              <button
                disabled={preflight ? !preflight.ok : false}
                onClick={async () => {
                  const devIds = launchModal.device_ids
                    .split(',')
                    .map((s) => s.trim())
                    .filter(Boolean)
                    .map(Number)
                  await api.launchContainer({
                    host_id: targetHost,
                    model_id: launchModal.model_id,
                    platform_key: launchModal.platform_key,
                    profile_name: launchModal.profile_name,
                    override_device_ids: devIds,
                    override_host_port: launchModal.host_port,
                  })
                  setLaunchModal(null)
                  onLaunched()
                }}
                className="rounded-lg bg-emerald-600 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                确认启动容器
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
