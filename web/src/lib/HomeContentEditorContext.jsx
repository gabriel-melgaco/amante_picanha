import { createContext, useContext } from 'react'

export const HomeContentEditorContext = createContext(null)

export function useHomeContentEditor() {
  return useContext(HomeContentEditorContext)
}
