export type CaptureState = 'idle' | 'starting' | 'listening' | 'interrupted' | 'error';

export type CaptureStatus = {
  state: CaptureState;
  error: string | null;
  segments: number;
  queued: number;
  sent: number;
  uploadError: string | null;
  hubURL: string;
  hasToken: boolean;
  wantListening: boolean;
};

export type SegmentEvent = { text: string; ts: number };

export type CaptureModuleEvents = {
  onSegment: (event: SegmentEvent) => void;
  onStatus: (status: CaptureStatus) => void;
};
