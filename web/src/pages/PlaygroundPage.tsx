import { useEffect, useState } from 'react'
import { Send } from 'lucide-react'
import { api, ManagedInstance } from '../api/client'

export function PlaygroundPage() {
  const [instances, setInstances] = useState<ManagedInstance[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [snippets, setSnippets] = useState<{ endpoint: string; curl: string; python: string } | null>(null)
  const [prompt, setPrompt] = useState('你好，请简要介绍一下你的能力。')
  const [reply, setReply] = useState('')
  const [metrics, setMetrics] = useState<{ ttft_ms: number; tokens_per_sec: number } | null>(null)
  const [sending, setSending] = useState(false)

  useEffect(() => {
    void api.listContainers().then((list) => {
      const active = list.filter((i) => i.container_status === 'running')
      setInstances(active)
      if (active.length > 0) setSelectedId(active[0].id)
    })
  }, [])

  useEffect(() => {
    if (!selectedId) return
    void api.getSnippets(selectedId).then(setSnippets).catch(() => setSnippets(null))
  }, [selectedId])

  const sendChat = async () => {
    if (!selectedId || !prompt.trim()) return
    setSending(true)
    setReply('')
    setMetrics(null)
    try {
      const resp = await fetch('/api/playground/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          instance_id: selectedId,
          messages: [{ role: 'user', content: prompt }],
        }),
      })
      const reader = resp.body?.getReader()
      const decoder = new TextDecoder()
      if (!reader) return
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        const text = decoder.decode(value)
        for (const line of text.split('\n')) {
          if (!line.startsWith('data: ')) continue
          const payload = line.slice(6).trim()
          if (payload === '[DONE]') continue
          try {
            const parsed = JSON.parse(payload)
            if (parsed.xpu_pilot_metrics) {
              setMetrics(parsed.xpu_pilot_metrics)
            } else {
              const delta = parsed.choices?.[0]?.delta?.content
              if (delta) setReply((prev) => prev + delta)
            }
          } catch {
            /* ignore */
          }
        }
      }
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-white">轻量测试台 (Playground)</h1>
        <p className="text-sm text-slate-400">向本地或经 SSH 隧道映射的已就绪模型发送流式推理测试并统计 TTFT 与吞吐率</p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-4">
          <div className="flex items-center justify-between gap-3">
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            >
              {instances.length === 0 && <option value="">无运行中实例</option>}
              {instances.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.container_name} ({i.service_status})
                </option>
              ))}
            </select>
            {metrics && (
              <div className="flex gap-3 text-xs text-emerald-300">
                <span>TTFT: {metrics.ttft_ms} ms</span>
                <span>Rate: {metrics.tokens_per_sec} chunks/s</span>
              </div>
            )}
          </div>

          <div className="min-h-48 rounded-lg border border-slate-800 bg-slate-950 p-4 text-sm text-slate-200 whitespace-pre-wrap">
            {reply || '发送测试消息以查看流式推理响应...'}
          </div>

          <div className="flex gap-2">
            <input
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
            <button
              onClick={sendChat}
              disabled={!selectedId || sending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              发送
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="text-sm font-medium text-white">API 调用代码</div>
          {snippets ? (
            <>
              <div className="text-xs text-slate-400">Endpoint: {snippets.endpoint}</div>
              <pre className="overflow-auto rounded bg-slate-950 p-2.5 text-xs text-sky-300 font-mono">
                {snippets.curl}
              </pre>
              <pre className="overflow-auto rounded bg-slate-950 p-2.5 text-xs text-emerald-300 font-mono">
                {snippets.python}
              </pre>
            </>
          ) : (
            <div className="text-xs text-slate-500">选择一个运行中实例以生成示例代码。</div>
          )}
        </div>
      </div>
    </div>
  )
}
