export const CLIENTS_CHANGED_EVENT = 'clients:changed'

export function notifyClientsChanged(kind, id = null, { uncertain = false } = {}) {
  window.dispatchEvent(new CustomEvent(CLIENTS_CHANGED_EVENT, {
    detail: { kind, id, uncertain: uncertain === true },
  }))
}
