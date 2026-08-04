import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart' as geo;
import 'package:mapbox_maps_flutter/mapbox_maps_flutter.dart';
import 'package:uuid/uuid.dart';

import 'api_client.dart';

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

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.mapboxToken});
  final String mapboxToken;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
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
    await _sendMessage(message, silent: false);
  }

  Future<void> _submitTypedMessage() async {
    final text = _chatController.text.trim();
    if (text.isEmpty) return;
    _chatController.clear();
    await _sendMessage(text);
  }

  Future<void> _sendMessage(String message, {bool silent = false}) async {
    if (!silent) _addBubble(message, true);
    setState(() => _sending = true);
    try {
      final result = await sendChatMessage(_sessionId, message);
      _addBubble(result.reply, false);
      if (result.routes.isNotEmpty) await _drawRoutes(result.routes);
    } catch (err) {
      _addBubble('Something went wrong talking to the backend: $err', false);
    } finally {
      setState(() => _sending = false);
    }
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
                            decoration: const InputDecoration(
                              hintText: 'Type a message...',
                              isDense: true,
                              border: OutlineInputBorder(),
                            ),
                            onSubmitted: (_) => _submitTypedMessage(),
                          ),
                        ),
                        const SizedBox(width: 8),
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
