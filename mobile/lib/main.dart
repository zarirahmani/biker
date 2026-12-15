import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart' as geo;
import 'package:mapbox_maps_flutter/mapbox_maps_flutter.dart';
import 'package:share_plus/share_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

import 'api_client.dart';
import 'voice.dart';
import 'voice_log.dart';

const String _consentKey = 'ai_data_consent_v1';

// Same fallback used by mapbox_app.html when geolocation is unavailable/denied.
const List<double> _defaultStart = [51.5074, -0.1278]; // London

// Mirrors PREFERENCES in mapbox_app.html.
const List<String> _preferenceOptions = [
  'Quiet',
  'Fast',
  'Scenic',
  'Flat',
  'Through parks or woods',
  'Beside the canal or river',
  'Hilly',
  'Avoid traffic',
  'No rush',
];

// Mirrors ROUTE_COLORS in mapbox_app.html.
const List<int> _routeColors = [0xFF2F6FED, 0xFF2FBF71, 0xFFE0663A];

void main() {
  runApp(const BikerApp());
}

class BikerApp extends StatelessWidget {
  const BikerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Biker',
      theme: ThemeData(
        colorSchemeSeed: const Color(0xFF2F6FED),
        useMaterial3: true,
      ),
      home: const _AppRoot(),
    );
  }
}

/// Fetches the Mapbox token from the backend and installs it globally
/// before building anything that touches the Mapbox SDK -- mirrors
/// `const { mapbox_token } = await fetch('/config')...` at the top of
/// mapbox_app.html's script.
class _AppRoot extends StatefulWidget {
  const _AppRoot();

  @override
  State<_AppRoot> createState() => _AppRootState();
}

class _AppRootState extends State<_AppRoot> {
  late Future<String> _tokenFuture;

  @override
  void initState() {
    super.initState();
    _tokenFuture = fetchMapboxToken().then((token) {
      MapboxOptions.setAccessToken(token);
      return token;
    });
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<String>(
      future: _tokenFuture,
      builder: (context, snapshot) {
        if (snapshot.hasError) {
          return Scaffold(
            body: Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  'Could not reach the backend at $apiBase.\n\n${snapshot.error}',
                  textAlign: TextAlign.center,
                ),
              ),
            ),
          );
        }
        if (!snapshot.hasData) {
          return const Scaffold(
            body: Center(child: CircularProgressIndicator()),
          );
        }
        return HomeScreen(mapboxToken: snapshot.data!);
      },
    );
  }
}

class _ChatMessage {
  _ChatMessage(this.text, this.isUser);
  final String text;
  final bool isUser;
}

enum _VoiceState { idle, listening, thinking, speaking }

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.mapboxToken});
  final String mapboxToken;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with WidgetsBindingObserver {
  final String _sessionId = const Uuid().v4();
  final TextEditingController _destinationController = TextEditingController();
  final TextEditingController _chatController = TextEditingController();
  final ScrollController _chatScroll = ScrollController();

  MapboxMap? _mapboxMap;
  CircleAnnotationManager? _markerManager;
  PolylineAnnotationManager? _routeManager;
  CircleAnnotation? _startMarker;
  CircleAnnotation? _destinationMarker;

  List<double>? _start; // [lat, lon]
  GeocodeResult? _destination;
  final Set<String> _preferences = {};
  bool _chipsVisible = false;
  bool _sending = false;
  final List<_ChatMessage> _messages = [
    _ChatMessage('Where would you like to cycle?', false),
  ];
  final List<String> _routeBadges = [];

  final VoiceRecorder _recorder = VoiceRecorder();
  final VoicePlayer _player = VoicePlayer();
  _VoiceState _voice = _VoiceState.idle;
  int _voiceTurn = 0; // bumped to abandon the current spoken turn
  Uint8List? _fillerAudio;
  final VoiceLogStore _voiceLogs = VoiceLogStore();
  VoiceTurnLog? _turnLog;
  List<double>? _lastSentLocation;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _voiceTurn++;
    _recorder.dispose();
    _player.dispose();
    _destinationController.dispose();
    _chatController.dispose();
    _chatScroll.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Never keep the mic open in the background. Not `inactive`: the mic
    // permission prompt itself causes that.
    if (state == AppLifecycleState.paused) {
      _recorder.cancel();
      _player.stop();
    }
  }

  Future<void> _onMapCreated(MapboxMap map) async {
    _mapboxMap = map;
    _markerManager = await map.annotations.createCircleAnnotationManager();
    _routeManager = await map.annotations.createPolylineAnnotationManager();
    _initLocation();
  }

  Future<void> _initLocation() async {
    try {
      var permission = await geo.Geolocator.checkPermission();
      if (permission == geo.LocationPermission.denied) {
        permission = await geo.Geolocator.requestPermission();
      }
      if (permission == geo.LocationPermission.denied ||
          permission == geo.LocationPermission.deniedForever) {
        _setStart(_defaultStart[0], _defaultStart[1]);
        return;
      }
      final position = await geo.Geolocator.getCurrentPosition(
        locationSettings: const geo.LocationSettings(
          timeLimit: Duration(seconds: 5),
        ),
      );
      _setStart(position.latitude, position.longitude);
    } catch (_) {
      // Denied, timed out, or location services off -- same fallback
      // mapbox_app.html uses when getCurrentPosition's error callback fires.
      _setStart(_defaultStart[0], _defaultStart[1]);
    }
  }

  Future<void> _setStart(double lat, double lon) async {
    setState(() => _start = [lat, lon]);
    final manager = _markerManager;
    if (manager == null) return;
    if (_startMarker != null) {
      await manager.delete(_startMarker!);
    }
    _startMarker = await manager.create(
      CircleAnnotationOptions(
        geometry: Point(coordinates: Position(lon, lat)),
        circleColor: 0xFF2FBF71,
        circleRadius: 8,
        circleStrokeColor: 0xFFFFFFFF,
        circleStrokeWidth: 2,
      ),
    );
  }

  Future<void> _submitDestination() async {
    final query = _destinationController.text.trim();
    if (query.isEmpty) return;
    final result = await geocode(query, widget.mapboxToken);
    if (result == null) {
      _addBubble('Could not find "$query" -- try a different search.', false);
      return;
    }
    setState(() {
      _destination = result;
      _chipsVisible = true;
    });

    final manager = _markerManager;
    if (manager != null) {
      if (_destinationMarker != null) {
        await manager.delete(_destinationMarker!);
      }
      _destinationMarker = await manager.create(
        CircleAnnotationOptions(
          geometry: Point(coordinates: Position(result.lon, result.lat)),
          circleColor: 0xFFE0663A,
          circleRadius: 8,
          circleStrokeColor: 0xFFFFFFFF,
          circleStrokeWidth: 2,
        ),
      );
    }
    await _mapboxMap?.flyTo(
      CameraOptions(
        center: Point(coordinates: Position(result.lon, result.lat)),
        zoom: 14,
      ),
      MapAnimationOptions(duration: 1000),
    );

    _addBubble(result.placeName, true);
    _addBubble(
      'What kind of route are you looking for? Pick one or more.',
      false,
    );
  }

  void _togglePreference(String label) {
    setState(() {
      if (_preferences.contains(label)) {
        _preferences.remove(label);
      } else {
        _preferences.add(label);
      }
    });
  }

  Future<void> _findRoute() async {
    final destination = _destination;
    if (destination == null) return;
    final start = _start;
    if (start == null) {
      _addBubble(
        "Still figuring out your departure point -- try again in a moment.",
        false,
      );
      return;
    }
    final prefs = _preferences.isEmpty
        ? 'no particular preference'
        : _preferences.join(', ');
    final message =
        'Plan a bike route from my departure point [${start[0]}, ${start[1]}] '
        'to ${destination.placeName} [${destination.lat}, ${destination.lon}]. '
        'Route preference: $prefs.';
    if (!await _ensureConsent()) return;
    await _sendMessage(message, silent: false);
  }

  Future<void> _submitTypedMessage() async {
    final text = _chatController.text.trim();
    if (text.isEmpty || _sending || !await _ensureConsent()) return;
    _chatController.clear();
    await _sendMessage(text);
  }

  /// Returns Biker's reply, or null if the request failed.
  Future<String?> _sendMessage(
    String message, {
    bool silent = false,
    Future<List<double>?>? location,
  }) async {
    if (!silent) _addBubble(message, true);
    setState(() => _sending = true);
    try {
      final position = _lastSentLocation = await (location ?? _liveLocation());
      final result = await sendChatMessage(
        _sessionId,
        message,
        location: position,
      );
      if (!mounted) return null;
      _addBubble(result.reply, false);
      if (result.routes.isNotEmpty) await _drawRoutes(result.routes);
      return result.reply;
    } catch (err) {
      if (mounted) {
        _addBubble('Something went wrong talking to the backend: $err', false);
      }
      return null;
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _onMicPressed() async {
    switch (_voice) {
      case _VoiceState.listening:
        await _recorder.stop(); // done talking: send it
      case _VoiceState.thinking:
        break; // button is disabled
      case _VoiceState.speaking:
        _turnLog?.bargeIn = _turnLog?.now;
        _voiceTurn++; // interrupt Biker and listen again
        await _player.stop();
        await _runVoiceTurn();
      case _VoiceState.idle:
        if (await _ensureConsent()) await _runVoiceTurn();
    }
  }

  /// One spoken exchange: listen, transcribe, ask Biker, read the reply aloud.
  Future<void> _runVoiceTurn() async {
    final turn = ++_voiceTurn;
    bool current() => mounted && turn == _voiceTurn;
    void show(_VoiceState state) {
      if (current()) setState(() => _voice = state);
    }

    VoiceTurnLog? log;
    show(_VoiceState.listening);
    try {
      if (!await _recorder.hasPermission()) {
        if (current()) {
          _addBubble(
            'I need the microphone to hear you. Turn it on in '
            'Settings > Apps > Biker.',
            false,
          );
        }
        return;
      }
      if (!current()) return;

      // Looked up while the rider talks, so it adds nothing to the wait.
      final location = _liveLocation();
      final recording = await _recorder.record();
      log = _turnLog = VoiceTurnLog(turn, _sessionId)
        ..silenceMs = _recorder.silence.inMilliseconds
        ..endpoint = recording.endpoint
        ..endpointAt = 0
        // The log's clock starts at the endpoint, so speech is before zero.
        ..speechStart = _sinceEnd(recording.firstVoice, recording)
        ..lastVoice = _sinceEnd(recording.lastVoice, recording);
      final audio = recording.audio;
      if (!current() || audio == null) return;

      show(_VoiceState.thinking);
      final heard = await transcribe(audio);
      log
        ..transcriptAt = log.now
        ..transcript = heard.text
        ..sttProvider = heard.provider
        ..sttServerMs = heard.ms;
      if (!current()) return;
      if (heard.text.isEmpty) {
        log.error = 'empty transcript';
        _addBubble(
          "Sorry, I didn't catch that. Tap the mic to try again.",
          false,
        );
        return;
      }

      var replied = false;
      final filler = _playFiller(() => current() && !replied, log);
      log.chatStart = log.now;
      final reply = await _sendMessage(heard.text, location: location);
      replied = true;
      log
        ..chatDone = log.now
        ..reply = reply
        ..sharedLocation = _lastSentLocation != null;
      if (reply == null || reply.trim().isEmpty) log.error = 'no reply';
      if (!current() || reply == null || reply.trim().isEmpty) return;

      final speech = await synthesize(reply);
      log
        ..ttsProvider = speech.provider
        ..ttsServerMs = speech.ms;
      await filler; // let a filler that already started finish
      if (!current()) return;
      show(_VoiceState.speaking);
      final thisLog = log;
      await _player.play(
        speech.audio,
        onStart: () => thisLog.audioStart = thisLog.now,
      );
      log.audioEnd = log.now;
    } catch (err) {
      log?.error = '$err';
      if (current()) _addBubble('Voice problem: $err', false);
    } finally {
      show(_VoiceState.idle);
      if (log != null) {
        // Measuring must never break the conversation.
        try {
          await _voiceLogs.add(log);
        } catch (_) {}
      }
    }
  }

  static int? _sinceEnd(Duration? at, Recording recording) =>
      at == null ? null : (at - recording.length).inMilliseconds;

  /// Routes take 15-20s, which is a long silence after speaking. Says
  /// something short if the reply isn't back quickly; never worth an error.
  Future<void> _playFiller(
    bool Function() stillWaiting,
    VoiceTurnLog log,
  ) async {
    try {
      final audio = _fillerAudio ??= (await synthesize(
        'Okay, let me check that.',
      )).audio;
      await Future<void>.delayed(const Duration(milliseconds: 1500));
      if (stillWaiting()) {
        await _player.play(audio, onStart: () => log.fillerStart = log.now);
      }
    } catch (_) {}
  }

  /// Asks once before anything the rider says, or their location, leaves the
  /// phone for the AI services. Returns whether they agreed.
  Future<bool> _ensureConsent() async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getBool(_consentKey) ?? false) return true;
    if (!mounted) return false;
    final agreed = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => AlertDialog(
        title: const Text('Before you ride'),
        content: const SingleChildScrollView(
          child: Text(
            'To answer you, Biker sends your messages, and your location if '
            'you allow it, to AI models through OpenRouter. If you use the '
            'microphone, Deepgram turns your voice into text and reads '
            'replies aloud. Map, route and weather services also receive the '
            'places you ask about.\n\n'
            'Biker can be wrong. Check road signs and closures, and set your '
            'route before you start riding.\n\n'
            'Privacy policy: bike.biker-app.uk/privacy',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Not now'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Agree'),
          ),
        ],
      ),
    );
    if (agreed != true) return false;
    await prefs.setBool(_consentKey, true);
    return true;
  }

  /// The rider's position right now as [lat, lon], or null if they haven't
  /// allowed it. Never the central-London fallback the map uses: Biker would
  /// plan a route from a place they aren't.
  Future<List<double>?> _liveLocation() async {
    try {
      final permission = await geo.Geolocator.checkPermission();
      if (permission != geo.LocationPermission.whileInUse &&
          permission != geo.LocationPermission.always) {
        return null;
      }
      geo.Position? position;
      try {
        position = await geo.Geolocator.getCurrentPosition(
          locationSettings: const geo.LocationSettings(
            timeLimit: Duration(seconds: 3),
          ),
        );
      } catch (_) {
        final last = await geo.Geolocator.getLastKnownPosition();
        final fresh =
            last != null &&
            DateTime.now().difference(last.timestamp) <
                const Duration(minutes: 2);
        if (fresh) position = last;
      }
      if (position == null) return null;
      // 4 decimals is about 10m: enough to find the street, no more precise
      // than needed.
      double round(double v) => double.parse(v.toStringAsFixed(4));
      return [round(position.latitude), round(position.longitude)];
    } catch (_) {
      return null;
    }
  }

  Future<void> _showVoiceLogs() async {
    final count = await _voiceLogs.count();
    if (!mounted) return;
    final box = context.findRenderObject() as RenderBox?;
    final action = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Voice test log'),
        content: Text(
          '$count voice ${count == 1 ? 'turn' : 'turns'} recorded on this '
          'phone: timings, what you said and what Biker replied. Nothing is '
          'sent unless you share it.',
        ),
        actions: [
          if (count > 0)
            TextButton(
              onPressed: () => Navigator.pop(context, 'delete'),
              child: const Text('Delete'),
            ),
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Close'),
          ),
          if (count > 0)
            FilledButton(
              onPressed: () => Navigator.pop(context, 'share'),
              child: const Text('Share'),
            ),
        ],
      ),
    );
    if (action == 'delete') await _voiceLogs.clear();
    if (action == 'share') {
      final log = await _voiceLogs.file();
      await SharePlus.instance.share(
        ShareParams(
          files: [XFile(log.path, mimeType: 'application/x-ndjson')],
          sharePositionOrigin: box == null
              ? null
              : box.localToGlobal(Offset.zero) & box.size,
        ),
      );
    }
  }

  Widget _buildMicButton() {
    final (icon, color, label) = switch (_voice) {
      _VoiceState.idle => (Icons.mic, null, 'Talk to Biker'),
      _VoiceState.listening => (
        Icons.stop,
        const Color(0xFFE0463A),
        'Stop and send',
      ),
      _VoiceState.thinking => (Icons.hourglass_top, null, 'Biker is thinking'),
      _VoiceState.speaking => (
        Icons.mic,
        const Color(0xFF2FBF71),
        'Interrupt and talk',
      ),
    };
    final busy =
        _voice == _VoiceState.thinking ||
        (_sending && _voice == _VoiceState.idle);
    return IconButton.filled(
      // No tooltip: it would compete with the long press, which opens the
      // voice test log.
      onLongPress: _showVoiceLogs,
      onPressed: busy ? null : _onMicPressed,
      style: color == null
          ? null
          : IconButton.styleFrom(
              backgroundColor: color,
              foregroundColor: Colors.white,
            ),
      icon: Icon(icon, semanticLabel: label),
    );
  }

  Future<void> _drawRoutes(List<RouteResult> routes) async {
    final manager = _routeManager;
    if (manager == null) return;
    await manager.deleteAll();

    final allPoints = <Point>[];
    setState(() => _routeBadges.clear());
    for (var i = 0; i < routes.length; i++) {
      final route = routes[i];
      final color = _routeColors[i % _routeColors.length];
      final coords = route.points
          .map((p) => Position(p[1], p[0]))
          .toList(); // [lat,lon] -> lng,lat
      allPoints.addAll(coords.map((p) => Point(coordinates: p)));
      await manager.create(
        PolylineAnnotationOptions(
          geometry: LineString(coordinates: coords),
          lineColor: color,
          lineWidth: 5,
        ),
      );
      setState(() {
        _routeBadges.add(
          'Route ${i + 1}: ${route.distanceKm} km, ${route.timeMin} min',
        );
      });
    }

    if (allPoints.isNotEmpty && _mapboxMap != null) {
      final camera = await _mapboxMap!.cameraForCoordinatesPadding(
        allPoints,
        CameraOptions(),
        MbxEdgeInsets(top: 60, left: 60, bottom: 60, right: 60),
        null,
        null,
      );
      await _mapboxMap!.flyTo(camera, MapAnimationOptions(duration: 1000));
    }
  }

  void _addBubble(String text, bool isUser) {
    setState(() => _messages.add(_ChatMessage(text, isUser)));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_chatScroll.hasClients) {
        _chatScroll.animateTo(
          _chatScroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Column(
        children: [
          Expanded(
            child: MapWidget(
              key: const ValueKey('mapWidget'),
              cameraOptions: CameraOptions(
                center: Point(
                  coordinates: Position(_defaultStart[1], _defaultStart[0]),
                ),
                zoom: 12,
              ),
              onMapCreated: _onMapCreated,
            ),
          ),
          SafeArea(
            top: false,
            child: Container(
              constraints: const BoxConstraints(maxHeight: 340),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surface,
                boxShadow: const [
                  BoxShadow(blurRadius: 8, color: Colors.black26),
                ],
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
                    child: TextField(
                      controller: _destinationController,
                      decoration: const InputDecoration(
                        labelText: 'Destination',
                        isDense: true,
                        border: OutlineInputBorder(),
                      ),
                      onSubmitted: (_) => _submitDestination(),
                    ),
                  ),
                  Flexible(
                    child: ListView.builder(
                      controller: _chatScroll,
                      shrinkWrap: true,
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      itemCount: _messages.length + _routeBadges.length,
                      itemBuilder: (context, index) {
                        if (index < _messages.length) {
                          final m = _messages[index];
                          return Align(
                            alignment: m.isUser
                                ? Alignment.centerRight
                                : Alignment.centerLeft,
                            child: Container(
                              margin: const EdgeInsets.symmetric(vertical: 4),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                                vertical: 10,
                              ),
                              constraints: BoxConstraints(
                                maxWidth:
                                    MediaQuery.of(context).size.width * 0.75,
                              ),
                              decoration: BoxDecoration(
                                color: m.isUser
                                    ? const Color(0xFF2F6FED)
                                    : const Color(0xFFF1F3F5),
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Text(
                                m.text,
                                style: TextStyle(
                                  color: m.isUser
                                      ? Colors.white
                                      : Colors.black87,
                                ),
                              ),
                            ),
                          );
                        }
                        final badge = _routeBadges[index - _messages.length];
                        return Container(
                          margin: const EdgeInsets.symmetric(vertical: 2),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 8,
                            vertical: 4,
                          ),
                          decoration: BoxDecoration(
                            color: Color(
                              _routeColors[(index - _messages.length) %
                                  _routeColors.length],
                            ),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            badge,
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 12,
                            ),
                          ),
                        );
                      },
                    ),
                  ),
                  if (_chipsVisible)
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      child: Wrap(
                        spacing: 6,
                        runSpacing: 6,
                        children: _preferenceOptions.map((label) {
                          final selected = _preferences.contains(label);
                          return ChoiceChip(
                            label: Text(label),
                            selected: selected,
                            onSelected: (_) => _togglePreference(label),
                          );
                        }).toList(),
                      ),
                    ),
                  if (_chipsVisible)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
                      child: SizedBox(
                        width: double.infinity,
                        child: ElevatedButton(
                          onPressed: _sending ? null : _findRoute,
                          child: const Text('Find my route'),
                        ),
                      ),
                    ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
                    child: Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _chatController,
                            decoration: InputDecoration(
                              hintText: switch (_voice) {
                                _VoiceState.idle => 'Type a message...',
                                _VoiceState.listening => 'Listening...',
                                _VoiceState.thinking => 'Thinking...',
                                _VoiceState.speaking => 'Tap mic to interrupt',
                              },
                              isDense: true,
                              border: const OutlineInputBorder(),
                            ),
                            onSubmitted: (_) => _submitTypedMessage(),
                          ),
                        ),
                        const SizedBox(width: 8),
                        _buildMicButton(),
                        const SizedBox(width: 4),
                        IconButton.filled(
                          onPressed: _sending ? null : _submitTypedMessage,
                          icon: const Icon(Icons.send),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
