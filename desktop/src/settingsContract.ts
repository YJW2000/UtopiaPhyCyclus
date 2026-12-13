export type AgentId = 'codex' | 'claude' | 'copilot' | 'opencode' | 'gemini' | 'cursor' | 'codebuddy' | 'qoder' | 'agy' | 'workbuddy'
  | 'pi' | 'grok' | 'kimi' | 'glm' | 'deepseek' | 'qwen'
export type ProviderId = AgentId
export type EnvironmentToolId = Exclude<AgentId, 'glm'> | 'git' | 'latex'

export interface LocalAgent {
  id: AgentId
  label: string
  installed: boolean
  images: boolean
  modelSelection?: boolean
  setup?: string
  loginCommand?: string | null
}

export interface ProviderStatus {
  agents: LocalAgent[]
  effectiveProvider?: ProviderId | null
}

export interface ModelChoice {
  agent: ProviderId
  model?: string
  modelName?: string
}

export interface AgentModel {
  id: string
  name: string
  images?: boolean
}

export type ModelCatalog = Partial<Record<ProviderId, AgentModel[]>>

export interface EnvironmentTool {
  id: EnvironmentToolId
  label: string
  installed: boolean
  path: string | null
  version: string | null
  source: 'bundled' | 'system' | null
  canInstall: boolean
  installMethod: string | null
  helpUrl: string | null
  installing: boolean
  detail: string | null
  progress?: string | null
  desktopDetected?: boolean
  syncTeX?: boolean | null
}

export interface EnvironmentStatus {
  tools: Record<EnvironmentToolId, EnvironmentTool>
}

export interface EnvironmentInstallResult {
  ok: boolean
  tool: EnvironmentToolId
  message: string
}
