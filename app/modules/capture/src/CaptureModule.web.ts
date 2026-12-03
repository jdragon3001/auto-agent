import { NativeModule, registerWebModule } from 'expo';

import { CaptureModuleEvents, CaptureStatus } from './Capture.types';

// Web/desktop builds only show the activity log; capture is iPhone-only for now.
class CaptureModule extends NativeModule<CaptureModuleEvents> {
  getStatus(): CaptureStatus {
    return { state: 'idle', error: 'capture is not available on web', segments: 0, queued: 0, sent: 0,
      uploadError: null, hubURL: '', hasToken: false, wantListening: false };
  }
  configure() {}
  async requestPermissions() { return { microphone: false, speech: false, notifications: false }; }
  async start() { throw new Error('capture is not available on web'); }
  async stop() {}
  submitText() {}
  flush() {}
  async transcribeFile(): Promise<string> { throw new Error('not available on web'); }
}

export default registerWebModule(CaptureModule, 'Capture');
