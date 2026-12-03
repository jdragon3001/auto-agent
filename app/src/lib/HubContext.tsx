import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from 'react';

import { HubConfig, loadConfig, saveConfig } from './config';

type Ctx = { config: HubConfig | null; ready: boolean; update: (c: HubConfig) => Promise<void> };

const HubCtx = createContext<Ctx>({ config: null, ready: false, update: async () => {} });

export function HubProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<HubConfig | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    loadConfig().then(setConfig).finally(() => setReady(true));
  }, []);
  const update = useCallback(async (c: HubConfig) => {
    await saveConfig(c);
    setConfig(await loadConfig());
  }, []);
  return <HubCtx.Provider value={{ config, ready, update }}>{children}</HubCtx.Provider>;
}

export const useHub = () => useContext(HubCtx);
