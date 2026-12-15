import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

/// Base URL of the FastAPI backend (biker/app/main.py).
///
/// Defaults to the deployed backend. Override for local testing (simulator,
/// a device via a tunnel, or the Android emulator at http://10.0.2.2:8000):
///   flutter run --dart-define=API_BASE=http://192.168.1.23:8000
const String apiBase = String.fromEnvironment(
  'API_BASE',
  defaultValue: 'https://bike.biker-app.uk',
);

class ChatResult {
  ChatResult({required this.reply, required this.routes});

  final String reply;
  final List<RouteResult> routes;
}

class RouteResult {
  RouteResult({
    required this.distanceKm,
    required this.timeMin,
    required this.points, // [lat, lon] pairs, same shape the backend returns
  });

  final double distanceKm;
  final double timeMin;
  final List<List<double>> points;
}

class GeocodeResult {
  GeocodeResult({
    required this.lat,
    required this.lon,
    required this.placeName,
  });

  final double lat;
  final double lon;
  final String placeName;
}

Future<String> fetchMapboxToken() async {
  final res = await http.get(Uri.parse('$apiBase/config'));
  if (res.statusCode != 200) {
    throw Exception('GET /config failed: ${res.statusCode} ${res.body}');
  }
  final data = jsonDecode(res.body) as Map<String, dynamic>;
  return data['mapbox_token'] as String;
}

/// [location] is the rider's live [lat, lon], used when they name no start.
Future<ChatResult> sendChatMessage(
  String sessionId,
  String message, {
  List<double>? location,
}) async {
  final res = await http.post(
    Uri.parse('$apiBase/chat'),
    headers: {'Content-Type': 'application/json'},
    body: jsonEncode({
      'session_id': sessionId,
      'message': message,
      if (location != null)
        'location': {'lat': location[0], 'lon': location[1]},
    }),
  );
  if (res.statusCode != 200) {
    throw Exception('Backend error ${res.statusCode}: ${res.body}');
  }
  final data = jsonDecode(res.body) as Map<String, dynamic>;
  final routesJson = (data['routes'] as List<dynamic>? ?? []);
  return ChatResult(
    reply: data['reply'] as String,
    routes: routesJson.map((r) {
      final map = r as Map<String, dynamic>;
      final points = (map['route'] as List<dynamic>)
          .map(
            (p) =>
                (p as List<dynamic>).map((v) => (v as num).toDouble()).toList(),
          )
          .toList();
      return RouteResult(
        distanceKm: (map['distance_km'] as num).toDouble(),
        timeMin: (map['time_min'] as num).toDouble(),
        points: points,
      );
    }).toList(),
  );
}

/// Speech to text. [audio] is AAC in an m4a file; text is '' if no words were
/// recognised.
Future<({String text, String? provider, int? ms})> transcribe(
  Uint8List audio,
) async {
  final res = await http
      .post(
        Uri.parse('$apiBase/stt'),
        headers: {'Content-Type': 'audio/mp4'},
        body: audio,
      )
      .timeout(const Duration(seconds: 40));
  if (res.statusCode != 200) {
    throw Exception('Speech recognition error ${res.statusCode}: ${res.body}');
  }
  final data = jsonDecode(res.body) as Map<String, dynamic>;
  return (
    text: data['text'] as String,
    provider: data['provider'] as String?,
    ms: (data['ms'] as num?)?.round(),
  );
}

/// Text to speech. [audio] is mp3.
Future<({Uint8List audio, String? provider, int? ms})> synthesize(
  String text,
) async {
  final res = await http
      .post(
        Uri.parse('$apiBase/tts'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'text': text}),
      )
      .timeout(const Duration(seconds: 40));
  if (res.statusCode != 200) {
    throw Exception('Speech error ${res.statusCode}: ${res.body}');
  }
  return (
    audio: res.bodyBytes,
    provider: res.headers['x-provider'],
    ms: int.tryParse(res.headers['x-ms'] ?? ''),
  );
}

/// Forward geocode via Mapbox's Geocoding API directly -- mirrors what
/// MapboxGeocoder (the JS plugin) does in mapbox_app.html, kept as a plain
/// HTTP call here since it needs no extra Flutter dependency.
Future<GeocodeResult?> geocode(String query, String mapboxToken) async {
  final url = Uri.parse(
    'https://api.mapbox.com/geocoding/v5/mapbox.places/${Uri.encodeComponent(query)}.json'
    '?access_token=$mapboxToken&limit=1',
  );
  final res = await http.get(url);
  if (res.statusCode != 200) return null;
  final data = jsonDecode(res.body) as Map<String, dynamic>;
  final features = data['features'] as List<dynamic>;
  if (features.isEmpty) return null;
  final feature = features.first as Map<String, dynamic>;
  final center = feature['center'] as List<dynamic>; // [lon, lat]
  return GeocodeResult(
    lat: (center[1] as num).toDouble(),
    lon: (center[0] as num).toDouble(),
    placeName: feature['place_name'] as String,
  );
}
