import { NativeModule, requireNativeModule } from 'expo';

import { CaptureModuleEvents, CaptureStatus } from './Capture.types';

declare class CaptureModule extends NativeModule<CaptureModuleEvents> {
  getStatus(): CaptureStatus;
  configure(hubURL: string, token: string | null, device: string): void;
  requestPermissions(): Promise<{ microphone: boolean; speech: boolean; notifications: boolean }>;
  start(): Promise<void>;
  stop(): Promise<void>;
  submitText(text: string, source: 'manual' | 'call_transcript', threadName: string): void;
  flush(): void;
  transcribeFile(path: string): Promise<string>;
}

export default requireNativeModule<CaptureModule>('Capture');
