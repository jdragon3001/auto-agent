// Incoming URLs (pairing links, shared audio files) are handled by <LinkHandler> in the root
// layout, which reads the raw URL. Keep the router on its current screen for those.
export function redirectSystemPath({ path }: { path: string | null; initial: boolean }) {
  if (!path) return path;
  if (path.startsWith('file://') || /^(autoagent:\/\/+)?\/?(pair|control)\b/.test(path)) return '/';
  return path;
}
