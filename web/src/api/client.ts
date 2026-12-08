export interface DiskPartition {
  mount_point: string
  total_bytes: number
  free_bytes: number
}

export interface XPUDevice {
  vendor: string
  index: number
  name: string
  memory_total_mb: number
  memory_used_mb: number
  utilization_pct: number | null
  memory_utilization_pct?: number | null
  temperature_c?: number | null
  power_draw_w?: number | null
  power_limit_w?: number | null
  fan_speed_pct?: number | null
  health?: string
  driver_version: string
}

export interface XPUProcessInfo {
  vendor: string
  device_index: number
  pid: number
  user: string
  process_name: string
  memory_used_mb: number
  elapsed_seconds: number
  elapsed_str: string
  command: string
  container_hint: string
}

export interface HostResourceTelemetry {
  cpu_usage_pct: number | null
  cpu_cores: number
  load_1m: number | null
  load_5m: number | null
  load_15m: number | null
  memory_total_bytes: number
  memory_used_bytes: number
  memory_available_bytes: number
  memory_cached_bytes: number
  swap_total_bytes: number
  swap_used_bytes: number
  net_rx_bps: number | null
  net_tx_bps: number | null
  uptime_seconds: number
  running_containers_count: number | null
}

export interface StorageMountInfo {
  mount_point: string
  device: string
  fs_type: string
  is_network: boolean
  total_bytes: number
  used_bytes: number
  free_bytes: number
  usage_pct: number
  status: string
  role_tags: string[]
  error: string | null
}

export interface SSHSessionInfo {
  user: string
  tty: string
  from_host: string
  login_at: string
}

export interface ActiveTunnelSummary {
  tunnel_id: string
  instance_id: string
  local_port: number
  remote_port: number
}

export interface SSHConnectionTelemetry {
  is_local: boolean
  connected: boolean
  rtt_ms: number | null
  ssh_host: string
  ssh_port: number
  ssh_user: string
  proxy_jump: string
  active_sessions: SSHSessionInfo[]
  active_tunnels: ActiveTunnelSummary[]
  error: string | null
}

export interface HostTelemetrySnapshot {
  host_id: string
  os_family: string
  xpu_summaries: XPUVendorSummary[]
  xpu_processes: XPUProcessInfo[]
  host_resources: HostResourceTelemetry
  ssh: SSHConnectionTelemetry
  storage_mounts: StorageMountInfo[]
  fast_updated_at: string | null
  medium_updated_at: string | null
  slow_updated_at: string | null
  errors: Record<string, string>
}

export interface XPUVendorSummary {
  vendor: string
  available: boolean
  driver_version: string
  runtime_ready: boolean
  runtime_name: string
  devices: XPUDevice[]
  notes: string[]
}

export interface DockerImage {
  repository: string
  tag: string
  image_id: string
  full_ref: string
  size: string
  created: string
  detected_engine: string | null
  manual_engine: string | null
}

export interface HostProbeSnapshot {
  host_id: string
  system: {
    os_family: string
    distro_name: string
    distro_version: string
    kernel: string
    arch: string
    oci_platform: string
    cpu_cores: number
    memory_total_bytes: number
    memory_available_bytes: number
    disks: DiskPartition[]
    notes: string[]
  }
  xpu_summaries: XPUVendorSummary[]
  docker: {
    installed: boolean
    daemon_running: boolean
    version: string
    oci_platform: string
    runtimes: string[]
    images: DockerImage[]
    error: string | null
  }
}

export interface HostItem {
  id: string
  name: string
  is_local: boolean
  source: string
  ssh_host: string | null
  ssh_port: number
  ssh_user: string | null
  ssh_identity_file: string | null
  ssh_proxy_jump: string | null
  use_sudo_docker: boolean
  remote_image_upload_dir: string | null
  remote_cleanup_image_archive: boolean | null
  model_root_dirs: string[]
  offline_mode: boolean
  probe_snapshot: HostProbeSnapshot | null
  last_probed_at: string | null
  last_error: string | null
}

export interface SSHCandidate {
  alias: string
  hostname: string
  port: number
  user: string | null
  identity_file: string | null
  proxy_jump: string | null
}

export interface ManagedInstance {
  id: string
  host_id: string
  container_id: string
  container_name: string
  model_id: string
  platform_key: string
  profile_name: string
  engine: string
  image: string
  device_ids: number[]
  host_port: number | null
  container_port: number | null
  docker_run_cmd: string
  container_status: string
  service_status: string
  last_health_detail: string | null
  archived_log_path: string | null
  created_at: string | null
}

export interface TaskItem {
  id: string
  task_type: string
  title: string
  host_id: string | null
  status: string
  stage: string
  progress_pct: number
  speed_bps: number | null
  eta_seconds: number | null
  message: string | null
  error: string | null
}

export interface ModelConfigItem {
  model_id: string
  display_name: string
  source: {
    modelscope_repo?: string | null
    huggingface_repo?: string | null
    default_dir_name: string
  }
  platforms: Record<
    string,
    {
      defaults: {
        engine: string
        image: string
        container_model_path: string
        shm_size?: string | null
        env?: Record<string, string>
      }
      profiles: Record<
        string,
        {
          description: string
          engine?: string | null
          image?: string | null
          device_ids: number[]
          host_port: number
          container_port: number
          serve_args: string[]
          extra_docker_args?: string[]
        }
      >
    }
  >
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const err = await res.json()
      msg = err.detail || msg
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  listHosts: () => req<HostItem[]>('/api/hosts'),
  scanSSH: () => req<SSHCandidate[]>('/api/hosts/ssh-config/scan'),
  importSSH: (aliases: string[]) =>
    req<HostItem[]>('/api/hosts/ssh-config/import', {
      method: 'POST',
      body: JSON.stringify({ aliases }),
    }),
  addHost: (body: Record<string, unknown>) =>
    req<HostItem>('/api/hosts', { method: 'POST', body: JSON.stringify(body) }),
  probeHost: (hostId: string) => req<HostProbeSnapshot>(`/api/hosts/${hostId}/probe`, { method: 'POST' }),
  getHostTelemetry: (hostId: string, tiers = 'fast,medium,slow') =>
    req<HostTelemetrySnapshot>(`/api/hosts/${hostId}/telemetry?tiers=${encodeURIComponent(tiers)}`),
  updateHostPolicy: (hostId: string, body: Record<string, unknown>) =>
    req<HostItem>(`/api/hosts/${hostId}/policy`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteHost: (hostId: string) => req<{ deleted: string }>(`/api/hosts/${hostId}`, { method: 'DELETE' }),

  tagImage: (host_id: string, image_ref: string, engine: string | null) =>
    req('/api/assets/images/tag', { method: 'POST', body: JSON.stringify({ host_id, image_ref, engine }) }),
  listCachedImages: () => req<{ filename: string; path: string; size_bytes: number }[]>('/api/assets/images/cache'),
  deleteCachedImage: (filename: string) =>
    req(`/api/assets/images/cache/${encodeURIComponent(filename)}`, { method: 'DELETE' }),
  scanHostModels: (hostId: string) =>
    req<{ name: string; root_dir: string; full_path: string; size_bytes: number }[]>(`/api/assets/models/${hostId}`),
  listLocalCachedModels: () =>
    req<{ name: string; path: string; size_bytes: number }[]>('/api/assets/models-cache/local'),
  downloadModel: (hub: string, repo_id: string, dir_name: string) =>
    req<{ task_id: string }>('/api/assets/models/download', {
      method: 'POST',
      body: JSON.stringify({ hub, repo_id, dir_name }),
    }),
  syncModel: (dir_name: string, target_host_id: string) =>
    req<{ task_id: string }>('/api/assets/models/sync', {
      method: 'POST',
      body: JSON.stringify({ dir_name, target_host_id }),
    }),

  listConfigs: () => req<ModelConfigItem[]>('/api/configs'),
  getConfig: (modelId: string) =>
    req<{ config: ModelConfigItem; raw_yaml: string }>(`/api/configs/${encodeURIComponent(modelId)}`),
  saveConfig: (cfg: ModelConfigItem) =>
    req('/api/configs', { method: 'POST', body: JSON.stringify(cfg) }),
  saveRawYAML: (modelId: string, raw_yaml: string) =>
    req(`/api/configs/${encodeURIComponent(modelId)}/raw`, {
      method: 'PUT',
      body: JSON.stringify({ raw_yaml }),
    }),
  deleteConfig: (modelId: string) =>
    req(`/api/configs/${encodeURIComponent(modelId)}`, { method: 'DELETE' }),
  previewLaunch: (body: Record<string, unknown>) =>
    req<{ command: string }>('/api/configs/preview', { method: 'POST', body: JSON.stringify(body) }),
  preflightLaunch: (body: Record<string, unknown>) =>
    req<{ ok: boolean; blocking_errors: string[]; warnings: string[]; image_present: boolean; weight_path: string | null }>(
      '/api/configs/preflight',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  listContainers: () => req<ManagedInstance[]>('/api/containers'),
  launchContainer: (body: Record<string, unknown>) =>
    req<{ task_id: string }>('/api/containers/launch', { method: 'POST', body: JSON.stringify(body) }),
  stopContainer: (id: string) => req(`/api/containers/${id}/stop`, { method: 'POST' }),
  startContainer: (id: string) => req(`/api/containers/${id}/start`, { method: 'POST' }),
  restartContainer: (id: string) => req(`/api/containers/${id}/restart`, { method: 'POST' }),
  deleteContainer: (id: string) => req(`/api/containers/${id}`, { method: 'DELETE' }),
  listTunnels: () => req<{ tunnel_id: string; instance_id: string; local_port: number; remote_port: number; local_url: string }[]>('/api/containers/tunnels/all'),
  openTunnel: (instanceId: string, local_port = 0) =>
    req(`/api/containers/${instanceId}/tunnel`, { method: 'POST', body: JSON.stringify({ local_port }) }),
  closeTunnel: (tunnelId: string) => req(`/api/containers/tunnels/${tunnelId}`, { method: 'DELETE' }),

  getSnippets: (instanceId: string) =>
    req<{ endpoint: string; curl: string; python: string }>(`/api/playground/${instanceId}/snippets`),

  listTasks: () => req<TaskItem[]>('/api/tasks'),
  cancelTask: (taskId: string) => req(`/api/tasks/${taskId}/cancel`, { method: 'POST' }),
  getTaskLog: (taskId: string) => req<{ content: string }>(`/api/tasks/${taskId}/log`),

  getSettings: () => req<Record<string, unknown>>('/api/settings'),
  updateSettings: (body: Record<string, unknown>) =>
    req<Record<string, unknown>>('/api/settings', { method: 'PATCH', body: JSON.stringify(body) }),
}
