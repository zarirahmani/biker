import 'package:biker_mobile/voice.dart';
import 'package:flutter_test/flutter_test.dart';

/// Feeds (level, duration) segments at 100ms steps; returns when it stopped.
Duration? run(EndpointDetector d, List<(double, int)> segments) {
  var ms = 0;
  for (final (db, length) in segments) {
    for (final end = ms + length; ms < end;) {
      ms += 100;
      if (d.add(db, Duration(milliseconds: ms))) {
        return Duration(milliseconds: ms);
      }
    }
  }
  return null;
}

void main() {
  test('stops 1.2s after speech in a quiet room', () {
    final d = EndpointDetector();
    final t = run(d, [(-55, 1000), (-20, 2000), (-55, 5000)]);
    expect(t, const Duration(milliseconds: 4200));
    expect(d.heardVoice, isTrue);
  });

  test('a short pause does not end the turn', () {
    final d = EndpointDetector();
    final t = run(d, [
      (-55, 500),
      (-20, 1000),
      (-55, 800),
      (-20, 1000),
      (-55, 3000),
    ]);
    expect(t, const Duration(milliseconds: 4500));
  });

  test('steady traffic noise is not speech, but talking over it is', () {
    final quiet = EndpointDetector();
    expect(run(quiet, [(-32, 9000)]), const Duration(seconds: 8));
    expect(quiet.heardVoice, isFalse);

    final d = EndpointDetector();
    final t = run(d, [(-32, 1000), (-14, 2000), (-32, 5000)]);
    expect(t, const Duration(milliseconds: 4200));
    expect(d.heardVoice, isTrue);
  });

  test('gives up after 30s', () {
    expect(
      run(EndpointDetector(), [(-50, 500), (-15, 40000)]),
      const Duration(seconds: 30),
    );
  });

  test('handles -infinity from a silent mic', () {
    final d = EndpointDetector();
    final t = run(d, [
      (double.negativeInfinity, 500),
      (-20, 1000),
      (double.negativeInfinity, 3000),
    ]);
    expect(t, const Duration(milliseconds: 2700));
  });
}
