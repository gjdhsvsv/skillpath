import type { LearningMode } from './api'

// An empty feature list still identifies a member. Only the server grants writes.
export function isPilotReadOnly(mode?: LearningMode) {
  return !!mode?.member && mode.features?.length === 0
}
