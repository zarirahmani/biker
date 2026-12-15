import 'dart:convert';
import 'dart:io';

import 'package:path_provider/path_provider.dart';

/// Timings for one spoken exchange. Times are milliseconds since the turn
/// began. Field names in [toJson] match mapbox_app.html's voice log, so app
/// and web logs can be analysed together.
class VoiceTurnLog {
  VoiceTurnLog(this.id, this.sessionId) : startedAt = DateTime.now().toUtc();

  final int id;
  final String sessionId;
  final DateTime startedAt;
  final Stopwatch _clock = Stopwatch()..start();

  int get now => _clock.elapsedMilliseconds;

  String? endpoint; // silence | manual | no_speech | max_length | cancelled
  int silenceMs = 0;
  int? speechStart, lastVoice, endpointAt;
  int? transcriptAt, chatStart, chatDone, fillerStart, audioStart, audioEnd;
  int? bargeIn, sttServerMs, ttsServerMs;
  String? transcript, reply, sttProvider, ttsProvider, error;
  bool sharedLocation = false;

  static int? _gap(int? from, int? to) =>
      from == null || to == null ? null : to - from;

  Map<String, dynamic> toJson() => {
    'platform': 'ios_app',
    'id': id,
    'session_id': sessionId,
    'started_at': startedAt.toIso8601String(),
    'stt_provider': sttProvider,
    'tts_provider': ttsProvider,
    'silence_ms': silenceMs,
    'endpoint': endpoint,
    'transcript': transcript,
    'reply': reply,
    'speech_ms': _gap(speechStart, lastVoice),
    'endpoint_wait_ms': _gap(lastVoice, endpointAt),
    'stt_ms': _gap(endpointAt, transcriptAt),
    'agent_ms': _gap(chatStart, chatDone),
    'tts_ms': _gap(chatDone, audioStart),
    // Rider stops talking -> Biker starts its actual answer.
    'response_gap_ms': _gap(lastVoice, audioStart),
    // Same, but to the "let me check" filler: the silence the rider hears.
    'filler_gap_ms': _gap(lastVoice, fillerStart),
    'audio_ms': _gap(audioStart, audioEnd),
    'stt_server_ms': sttServerMs,
    'tts_server_ms': ttsServerMs,
    'barged_in': bargeIn != null,
    'barge_in_after_ms': _gap(audioStart, bargeIn),
    'shared_location': sharedLocation,
    'error': error,
  };
}

/// Voice logs, one JSON object per line. Kept only on this phone (they contain
/// what was said) until the rider chooses to share them.
class VoiceLogStore {
  VoiceLogStore({Future<Directory> Function()? directory})
    : _directory = directory ?? getApplicationDocumentsDirectory;

  final Future<Directory> Function() _directory;

  Future<File> file() async =>
      File('${(await _directory()).path}/biker-voice-log.jsonl');

  Future<void> add(VoiceTurnLog turn) async => (await file()).writeAsString(
    '${jsonEncode(turn.toJson())}\n',
    mode: FileMode.append,
    flush: true,
  );

  Future<int> count() async {
    final log = await file();
    return await log.exists() ? (await log.readAsLines()).length : 0;
  }

  Future<void> clear() async {
    final log = await file();
    if (await log.exists()) await log.delete();
  }
}
