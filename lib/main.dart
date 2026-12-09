import 'package:flutter/material.dart';

void main() => runApp(const XArtShad());

class XArtShad extends StatelessWidget {
  const XArtShad({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
    debugShowCheckedModeBanner: false,
    title: 'xArt Shad',
    theme: ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: const Color(0xFF080B13),
      colorScheme: ColorScheme.fromSeed(
        seedColor: const Color(0xFF8A78FF),
        brightness: Brightness.dark,
      ),
      useMaterial3: true,
    ),
    home: const HomePage(),
  );
}

class HomePage extends StatefulWidget {
  const HomePage({super.key});
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  int tab = 0;
  final names = ['خانه', 'حساب‌ها', 'مخاطبین', 'آمار', 'تنظیمات'];
  final icons = [
    Icons.grid_view_rounded,
    Icons.account_circle_outlined,
    Icons.people_alt_outlined,
    Icons.query_stats_rounded,
    Icons.settings_outlined,
  ];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('xArt Shad',
          style: TextStyle(fontWeight: FontWeight.bold)),
        actions: [
          IconButton(
            onPressed: () => ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(content: Text('اتصال شاد هنوز راه‌اندازی نشده است')),
            ),
            icon: const Icon(Icons.cloud_outlined),
          ),
        ],
      ),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(
                padding: const EdgeInsets.all(24),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(28),
                  gradient: const LinearGradient(
                    colors: [Color(0xFF29234B), Color(0xFF111827)],
                  ),
                  border: Border.all(color: Colors.white12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('X.ART  /  SHAD',
                      style: TextStyle(color: Color(0xFFB7AEFF), letterSpacing: 2)),
                    const SizedBox(height: 20),
                    Text(names[tab],
                      style: const TextStyle(fontSize: 28, fontWeight: FontWeight.bold)),
                    const SizedBox(height: 8),
                    const Text('مدیریت حساب‌ها و ارتباطات شاد'),
                    const SizedBox(height: 18),
                    const Text('VERSION 4.0.1'),
                  ],
                ),
              ),
              const SizedBox(height: 22),
              const Text('دسترسی سریع',
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
              const SizedBox(height: 14),
              Expanded(
                child: GridView.count(
                  crossAxisCount: 2,
                  crossAxisSpacing: 12,
                  mainAxisSpacing: 12,
                  childAspectRatio: 1.5,
                  children: [
                    _Tile(Icons.add_circle_outline, 'افزودن حساب',
                      () => _notify('اتصال واقعی در مرحله بعد اضافه می‌شود')),
                    _Tile(Icons.contacts_outlined, 'مخاطبین',
                      () => setState(() => tab = 2)),
                    _Tile(Icons.verified_user_outlined, 'رضایت مخاطبین',
                      () => setState(() => tab = 2)),
                    _Tile(Icons.security_outlined, 'امنیت نشست‌ها',
                      () => setState(() => tab = 4)),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
      bottomNavigationBar: SafeArea(
        minimum: const EdgeInsets.fromLTRB(12, 0, 12, 12),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 8),
          decoration: BoxDecoration(
            color: const Color(0xFF171D2B),
            borderRadius: BorderRadius.circular(24),
            border: Border.all(color: Colors.white10),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceAround,
            children: List.generate(names.length, (i) => IconButton(
              onPressed: () => setState(() => tab = i),
              color: tab == i ? const Color(0xFFB7AEFF) : Colors.white54,
              icon: Icon(icons[i]),
              tooltip: names[i],
            )),
          ),
        ),
      ),
    );
  }

  void _notify(String text) => ScaffoldMessenger.of(context)
    .showSnackBar(SnackBar(content: Text(text)));
}

class _Tile extends StatelessWidget {
  const _Tile(this.icon, this.title, this.onTap);
  final IconData icon;
  final String title;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: const Color(0xFF151B2A),
    borderRadius: BorderRadius.circular(22),
    child: InkWell(
      borderRadius: BorderRadius.circular(22),
      onTap: onTap,
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(icon, size: 29, color: const Color(0xFFB7AEFF)),
          const SizedBox(height: 10),
          Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        ],
      ),
    ),
  );
}
