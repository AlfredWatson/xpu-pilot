import { useEffect, useState } from 'react'
import { Save, XCircle } from 'lucide-react'
import { api, TaskItem } from '../api/client'

export function SettingsTasksPage({ tasks }: { tasks: TaskItem[] }) {
  const [settings, setSettings] = useState<Record<string, unknown> | null>(null)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)

  useEffect(() => {
    void api.getSettings().then(setSettings)
  }, [])

  const save = async () => {
    if (!settings) return
    await api.updateSettings({
      default_remote_image_upload_dir: settings.default_remote_image_upload_dir,
      remote_cleanup_image_archive: settings.remote_cleanup_image_archive,
      local_cleanup_image_archive: settings.local_cleanup_image_archive,
      proxy_url: settings.proxy_url,
      hf_endpoint: settings.hf_endpoint,
      modelscope_endpoint: settings.modelscope_endpoint,
      monitor_fast_interval_sec: Number(settings.monitor_fast_interval_sec || 3),
      monitor_medium_interval_sec: Number(settings.monitor_medium_interval_sec || 10),
      monitor_slow_interval_sec: Number(settings.monitor_slow_interval_sec || 90),
    })
    setSavedMsg('全局设置已保存至 ./configs/settings.yaml')
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-white">异步任务中心 & 全局设置</h1>
        <p className="text-sm text-slate-400">配置镜像上传目录、本地/远端压缩包清理策略、代理与 Hub 镜像源</p>
      </div>

      {savedMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-4 py-2 text-sm text-emerald-200">
          {savedMsg}
        </div>
      )}

      {settings && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <div className="grid gap-4 md:grid-cols-2 text-sm">
            <div>
              <label className="text-xs text-slate-400">远端镜像默认上传目录</label>
              <input
                value={String(settings.default_remote_image_upload_dir || '')}
                onChange={(e) =>
                  setSettings({ ...settings, default_remote_image_upload_dir: e.target.value })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">HTTP/SOCKS 代理地址 (可选)</label>
              <input
                value={String(settings.proxy_url || '')}
                onChange={(e) => setSettings({ ...settings, proxy_url: e.target.value })}
                placeholder="http://127.0.0.1:7890"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">HuggingFace Endpoint</label>
              <input
                value={String(settings.hf_endpoint || '')}
                onChange={(e) => setSettings({ ...settings, hf_endpoint: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">ModelScope Endpoint</label>
              <input
                value={String(settings.modelscope_endpoint || '')}
                onChange={(e) => setSettings({ ...settings, modelscope_endpoint: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-3 text-sm pt-2 border-t border-slate-800">
            <div>
              <label className="text-xs text-slate-400">显卡/进程高频轮巡 (秒, ≥1)</label>
              <input
                type="number"
                min={1}
                value={Number(settings.monitor_fast_interval_sec ?? 3)}
                onChange={(e) =>
                  setSettings({ ...settings, monitor_fast_interval_sec: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">主机/SSH 中频轮巡 (秒, ≥3)</label>
              <input
                type="number"
                min={3}
                value={Number(settings.monitor_medium_interval_sec ?? 10)}
                onChange={(e) =>
                  setSettings({ ...settings, monitor_medium_interval_sec: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">磁盘/网络存储低频轮巡 (秒, ≥15)</label>
              <input
                type="number"
                min={15}
                value={Number(settings.monitor_slow_interval_sec ?? 90)}
                onChange={(e) =>
                  setSettings({ ...settings, monitor_slow_interval_sec: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-6 text-sm text-slate-200">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(settings.remote_cleanup_image_archive)}
                onChange={(e) =>
                  setSettings({ ...settings, remote_cleanup_image_archive: e.target.checked })
                }
              />
              远端 docker load 完成后自动删除远端镜像压缩包
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={Boolean(settings.local_cleanup_image_archive)}
                onChange={(e) =>
                  setSettings({ ...settings, local_cleanup_image_archive: e.target.checked })
                }
              />
              传输加载完成后自动删除本地 ./resources/images 压缩包
            </label>
          </div>

          <div className="flex justify-end">
            <button
              onClick={save}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white"
            >
              <Save className="h-4 w-4" />
              保存设置
            </button>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
        <div className="text-sm font-medium text-white">最近流水线任务 ({tasks.length})</div>
        <div className="space-y-2">
          {tasks.map((t) => (
            <div key={t.id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-medium text-white">
                  {t.title} <span className="text-slate-500">({t.id})</span>
                </span>
                <div className="flex items-center gap-2">
                  <span className="text-sky-400">{t.stage}</span>
                  <span>{t.progress_pct}%</span>
                  {t.status === 'running' && (
                    <button
                      onClick={() => void api.cancelTask(t.id)}
                      className="text-rose-400 hover:text-rose-300 inline-flex items-center gap-0.5"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      取消
                    </button>
                  )}
                </div>
              </div>
              <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                <div
                  className={`h-full ${t.status === 'failed' ? 'bg-rose-500' : 'bg-sky-500'}`}
                  style={{ width: `${t.progress_pct}%` }}
                />
              </div>
              {t.message && <div className="text-slate-400">{t.message}</div>}
              {t.error && <div className="text-rose-400">{t.error}</div>}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
