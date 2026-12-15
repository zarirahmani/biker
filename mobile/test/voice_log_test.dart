import 'dart:convert';
import 'dart:io';

import 'package:biker_mobile/voice_log.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('works out gaps between steps', () {
    final log = VoiceTurnLog(1, 's')
      ..speechStart = -3200
      ..lastVoice = -1200
      ..endpointAt = 0
      ..transcriptAt = 800
      ..chatStart = 800
      ..fillerStart = 2400
      ..chatDone = 14800
      ..audioStart = 15800
      ..bargeIn = 17800
      ..audioEnd = 17850;
    final json = log.toJson();
    expect(json['speech_ms'], 2000);
    expect(json['endpoint_wait_ms'], 1200);
    expect(json['stt_ms'], 800);
    expect(json['agent_ms'], 14000);
    expect(json['tts_ms'], 1000);
    expect(json['response_gap_ms'], 17000);
    expect(json['filler_gap_ms'], 3600);
    expect(json['barged_in'], isTrue);
    expect(json['barge_in_after_ms'], 2000);
  });

  test('missing steps are null, not wrong numbers', () {
    final json = (VoiceTurnLog(1, 's')..endpoint = 'no_speech').toJson();
    expect(json['response_gap_ms'], isNull);
    expect(json['speech_ms'], isNull);
    expect(json['barged_in'], isFalse);
  });

  test('store appends one line per turn and clears', () async {
    final dir = await Directory.systemTemp.createTemp();
    final store = VoiceLogStore(directory: () async => dir);
    expect(await store.count(), 0);
    await store.add(VoiceTurnLog(1, 's')..transcript = 'line one\nline two');
    await store.add(VoiceTurnLog(2, 's'));
    expect(await store.count(), 2);
    final first = (await (await store.file()).readAsLines()).first;
    expect(jsonDecode(first)['transcript'], 'line one\nline two');
    await store.clear();
    expect(await store.count(), 0);
    await dir.delete(recursive: true);
  });
}
