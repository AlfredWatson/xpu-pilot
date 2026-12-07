import { useEffect, useState } from 'react'
import { Activity, Box, Cpu, FileCode2, MessageSquare, Settings } from 'lucide-react'
import { api, TaskItem } from './api/client'
import { HostsPage } from './pages/HostsPage'
import { AssetsPage } from './pages/AssetsPage'
import { ConfigsPage } from './pages/ConfigsPage'
import { InstancesPage } from './pages/InstancesPage'
import { PlaygroundPage } from './pages/PlaygroundPage'
import { SettingsTasksPage } from './pages/SettingsTasksPage'

type NavTab = 'hosts' | 'assets' | 'configs' | 'instances' | 'playground' | 'settings'

export default function App() {
  const [tab, setTab] = useState<NavTab>('hosts')
  const [tasks, setTasks] = useState<TaskItem[]>([])

  useEffect(() => {
    void api.listTasks().then(setTasks).catch(() => {})
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/api/ws/events`)
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'task_update' && msg.task) {
          setTasks((prev) => {
            const exists = prev.some((t) => t.id === msg.task.id)
            if (exists) return prev.map((t) => (t.id === msg.task.id ? msg.task : t))
            return [msg.task, ...prev]
          })
        }
      } catch {
        /* ignore */
      }
    }
    return () => ws.close()
  }, [])

  const runningTasks = tasks.filter((t) => t.status === 'running' || t.status === 'pending')

  const navItems: { id: NavTab; label: string; icon: typeof Cpu }[] = [
    { id: 'hosts', label: '节点与算力', icon: Cpu },
    { id: 'assets', label: '镜像与权重', icon: Box },
    { id: 'configs', label: '启动配置', icon: FileCode2 },
    { id: 'instances', label: '运行实例', icon: Activity },
    { id: 'playground', label: '测试台', icon: MessageSquare },
    { id: 'settings', label: '任务与设置', icon: Settings },
  ]

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      <aside className="w-56 shrink-0 border-r border-slate-800 bg-slate-900/50 p-4 flex flex-col justify-between">
        <div className="space-y-6">
          <div className="px-2">
            <div className="text-lg font-bold tracking-tight text-white">XPU-Pilot</div>
            <div className="text-xs text-slate-400">异构算力模型容器控制台</div>
          </div>
          <nav className="space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon
              const active = tab === item.id
              return (
                <button
                  key={item.id}
                  onClick={() => setTab(item.id)}
                  className={`w-full flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                    active
                      ? 'bg-sky-600 text-white'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </button>
              )
            })}
          </nav>
        </div>

        {runningTasks.length > 0 && (
          <button
            onClick={() => setTab('settings')}
            className="rounded-lg border border-sky-500/40 bg-sky-950/40 p-3 text-left text-xs space-y-1"
          >
            <div className="font-medium text-sky-300">后台任务进行中 ({runningTasks.length})</div>
            <div className="truncate text-slate-300">{runningTasks[0].title}</div>
            <div className="h-1 w-full rounded bg-slate-800 overflow-hidden">
              <div className="h-full bg-sky-500" style={{ width: `${runningTasks[0].progress_pct}%` }} />
            </div>
          </button>
        )}
      </aside>

      <main className="flex-1 p-6 overflow-y-auto">
        <div className="mx-auto max-w-6xl">
          {tab === 'hosts' && <HostsPage />}
          {tab === 'assets' && <AssetsPage />}
          {tab === 'configs' && <ConfigsPage onLaunched={() => setTab('instances')} />}
          {tab === 'instances' && <InstancesPage />}
          {tab === 'playground' && <PlaygroundPage />}
          {tab === 'settings' && <SettingsTasksPage tasks={tasks} />}
        </div>
      </main>
    </div>
  )
}
