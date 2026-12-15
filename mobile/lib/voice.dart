import 'dart:async';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:record/record.dart';

/// Decides when the rider has finished talking, from mic levels alone.
///
/// Mirrors the silence-based endpointing in mapbox_app.html, except the
/// "is this speech?" level adapts to background noise: a fixed one would hear
/// traffic or wind as endless speech.
class EndpointDetector {
  EndpointDetector({
    this.silence = const Duration(milliseconds: 1200),
    this.noSpeechTimeout = const Duration(seconds: 8),
    this.maxLength = const Duration(seconds: 30),
  });

  final Duration silence;
  final Duration noSpeechTimeout;
  final Duration maxLength;

  static const double _quietRoomDb = -38; // roughly the web app's RMS 0.015
  static const double _aboveNoiseDb = 10;
  static const double _loudestThresholdDb = -18;

  double? _noiseDb;
  Duration? _firstVoice;
  Duration? _lastVoice;

  Duration? get firstVoice => _firstVoice;
  Duration? get lastVoice => _lastVoice;

  /// Why [add] returned true: silence, no_speech or max_length.
  String? get reason => _reason;
  String? _reason;

  bool get heardVoice => _lastVoice != null;

  double get thresholdDb => max(
    _quietRoomDb,
    (_noiseDb ?? _quietRoomDb) + _aboveNoiseDb,
  ).clamp(_quietRoomDb, _loudestThresholdDb);

  /// Feed one mic level (dBFS, 0 = loudest) taken [elapsed] after recording
  /// began. Returns true once recording should stop.
  bool add(double db, Duration elapsed) {
    if (!db.isFinite) db = -160;
    // Drop to a quieter level at once, rise slowly -- so speech itself is not
    // learned as background noise.
    final noise = _noiseDb;
    _noiseDb = noise == null || db < noise ? db : noise + 0.05;

    if (db > thresholdDb) {
      _firstVoice ??= elapsed;
      _lastVoice = elapsed;
    }

    final lastVoice = _lastVoice;
    if (elapsed >= maxLength) {
      _reason = 'max_length';
    } else if (lastVoice == null) {
      if (elapsed >= noSpeechTimeout) _reason = 'no_speech';
    } else if (elapsed - lastVoice >= silence) {
      _reason = 'silence';
    }
    return _reason != null;
  }
}

/// What one recording captured. Times count from when the mic opened.
class Recording {
  const Recording({
    required this.audio,
    required this.endpoint,
    required this.length,
    this.firstVoice,
    this.lastVoice,
  });

  final Uint8List? audio; // AAC in an m4a file; null if there's nothing to send
  final String
  endpoint; // silence | manual | no_speech | max_length | cancelled
  final Duration length;
  final Duration? firstVoice;
  final Duration? lastVoice;
}

/// Records one spoken message at a time.
class VoiceRecorder {
  final AudioRecorder _recorder = AudioRecorder();
  StreamSubscription<Amplitude>? _levels;
  Completer<Recording>? _result;
  EndpointDetector _detector = EndpointDetector();
  final Stopwatch _clock = Stopwatch();
  bool _stopping = false;

  Future<bool> hasPermission() => _recorder.hasPermission();

  /// How long a pause ends the rider's turn.
  Duration get silence => _detector.silence;

  /// Records until the rider goes quiet or [stop] is called.
  Future<Recording> record() async {
    final result = _result = Completer<Recording>();
    final detector = _detector = EndpointDetector();
    _clock
      ..stop()
      ..reset();
    _stopping = false;
    final path =
        '${Directory.systemTemp.path}/biker_mic_${DateTime.now().microsecondsSinceEpoch}.m4a';
    await _recorder.start(
      const RecordConfig(
        encoder: AudioEncoder.aacLc,
        sampleRate: 16000,
        numChannels: 1,
      ),
      path: path,
    );
    if (result.isCompleted) {
      // Stopped while the mic was still opening: make sure it closes.
      await _recorder.cancel();
      return result.future;
    }
    _clock.start();
    _levels = _recorder
        .onAmplitudeChanged(const Duration(milliseconds: 100))
        .listen((level) {
          if (detector.add(level.current, _clock.elapsed)) {
            _finish(detector.reason!, keep: detector.heardVoice);
          }
        });
    return result.future;
  }

  /// Ends the recording now and sends what was said so far. Skips the
  /// heard-voice check: in heavy wind a tap is the rider's reliable way to
  /// say "I'm done".
  Future<void> stop() => _finish('manual', keep: true);

  /// Ends the recording and throws it away.
  Future<void> cancel() => _finish('cancelled', keep: false);

  Future<void> _finish(String endpoint, {required bool keep}) async {
    final result = _result;
    if (result == null || result.isCompleted || _stopping) return;
    _stopping = true;
    _clock.stop();
    await _levels?.cancel();
    _levels = null;
    try {
      final path = await _recorder.stop();
      Uint8List? audio;
      if (path != null) {
        final file = File(path);
        if (keep) audio = await file.readAsBytes();
        await file.delete();
      }
      result.complete(
        Recording(
          audio: audio,
          endpoint: endpoint,
          length: _clock.elapsed,
          firstVoice: _detector.firstVoice,
          lastVoice: _detector.lastVoice,
        ),
      );
    } catch (err, stack) {
      result.completeError(err, stack);
    }
  }

  Future<void> dispose() async {
    await cancel();
    await _recorder.dispose();
  }
}

/// Plays Biker's spoken replies.
class VoicePlayer {
  final AudioPlayer _player = AudioPlayer();
  Completer<void>? _playing;
  bool _configured = false;

  /// Plays an mp3. Completes when it ends or [stop] is called. [onStart] runs
  /// once sound is actually playing.
  Future<void> play(Uint8List mp3, {void Function()? onStart}) async {
    await stop();
    if (!_configured) {
      // Same session type the recorder uses, so switching between listening
      // and speaking doesn't move the sound to the quiet earpiece.
      await _player.setAudioContext(
        AudioContext(
          iOS: AudioContextIOS(
            category: AVAudioSessionCategory.playAndRecord,
            options: const {
              AVAudioSessionOptions.defaultToSpeaker,
              AVAudioSessionOptions.allowBluetooth,
              AVAudioSessionOptions.allowBluetoothA2DP,
            },
          ),
        ),
      );
      _configured = true;
    }
    final done = _playing = Completer<void>();
    final file = File(
      '${Directory.systemTemp.path}/biker_say_${DateTime.now().microsecondsSinceEpoch}.mp3',
    );
    await file.writeAsBytes(mp3);
    final ended = _player.onPlayerComplete.listen((_) {
      if (!done.isCompleted) done.complete();
    });
    try {
      // stop() may have been called while the file was being written.
      if (!done.isCompleted) {
        await _player.play(DeviceFileSource(file.path));
        if (!done.isCompleted) onStart?.call();
      }
      await done.future;
    } finally {
      await ended.cancel();
      if (await file.exists()) await file.delete();
    }
  }

  Future<void> stop() async {
    final playing = _playing;
    _playing = null;
    if (playing == null) return;
    if (!playing.isCompleted) playing.complete();
    await _player.stop();
  }

  Future<void> dispose() async {
    await stop();
    await _player.dispose();
  }
}
