Pod::Spec.new do |s|
  s.name           = 'Capture'
  s.version        = '1.0.0'
  s.summary        = 'Background microphone capture and on-device transcription for autoagent'
  s.description    = 'Records continuously in the background, transcribes with SpeechAnalyzer, uploads text to the hub.'
  s.author         = ''
  s.homepage       = 'https://docs.expo.dev/modules/'
  s.platforms      = { :ios => '26.0' }
  s.source         = { git: '' }
  s.static_framework = true

  s.dependency 'ExpoModulesCore'
  s.frameworks = 'AVFoundation', 'Speech', 'UserNotifications', 'Security'

  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'SWIFT_VERSION' => '5.0',
  }

  s.source_files = "**/*.{h,m,mm,swift,hpp,cpp}"
end
