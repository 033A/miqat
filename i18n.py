"""Lightweight multi-language and RTL localization engine.

Uses only the Python standard library, with an optional PyQt6 helper to apply
layout direction (`RightToLeft` / `LeftToRight`) to a `QApplication` or widget.
"""

from __future__ import annotations

from typing import Any

SUPPORTED_LANGUAGES: list[tuple[str, str, bool]] = [
    ("en", "English", False),
    ("ar", "العربية", True),
    ("de", "Deutsch", False),
    ("tr", "Türkçe", False),
    ("fr", "Français", False),
    ("id", "Bahasa Indonesia", False),
    ("ur", "اردو", True),
]

RTL_LANGUAGES: frozenset[str] = frozenset({"ar", "ur"})

_SUPPORTED_CODES: frozenset[str] = frozenset(code for code, _name, _rtl in SUPPORTED_LANGUAGES)
_ACTIVE_LANGUAGE: str = "en"

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        # App / Hero / Mini timer
        "app_title": "{city} — Prayer-Anchored Schedule",
        "hero_loading": "Loading schedule...",
        "hero_now": "NOW: {title}  ({rem}m left)",
        "hero_now_free": "NOW: Free / Transition Window",
        "hero_next": "NEXT: {title} in {eta} ({time})",
        "hero_done": "All scheduled blocks completed for today.",
        "mini_open_timer": "Open Timer",
        # Tabs
        "tab_schedule": "Schedule",
        "tab_focus": "Focus Timer",
        "tab_streaks": "Streaks & Log",
        "tab_settings": "Settings",
        "tab_prelock": "🔒 Pre-Lock Workspaces",
        "tab_guard": "🛡️ Content Guard",
        # Prayers
        "prayer_Fajr": "Fajr",
        "prayer_Sunrise": "Sunrise",
        "prayer_Dhuhr": "Dhuhr",
        "prayer_Asr": "Asr",
        "prayer_Maghrib": "Maghrib",
        "prayer_Isha": "Isha",
        "prayer_Bedtime": "Bedtime",
        # Schedule tab
        "btn_today": "Today",
        "btn_add_task": "+ Add Task",
        "mode_auto": "Auto (By Day)",
        "mode_uni": "Force Uni Day (Mon)",
        "mode_open": "Force Open Day (Tue)",
        "season_winter": "Winter",
        "season_spring": "Spring / Autumn",
        "season_summer": "Summer",
        "src_live": "Live API",
        "src_offline": "Solar Offline",
        "lbl_reflection": "Reflection:",
        "ph_reflection": "What went well today? What to fix tomorrow?",
        "btn_compact": "Compact View",
        "btn_now": "Jump to Now",
        "badge_prayer": "Prayer",
        "badge_fixed": "Fixed",
        "badge_overlap": "Overlap",
        "badge_today": "Today Only",
        "btn_focus": "Focus",
        "ph_note": "Add a quick note...",
        "rec_move_today": "Move Today",
        "rec_move_perm": "Move Permanently",
        "rec_dismiss": "Dismiss",
        "collision_title": "Schedule Collisions ({count})",
        "no_tasks": "No tasks scheduled for this day.",
        "confirm_delete_title": "Delete Task",
        "confirm_delete_body": "Delete '{title}' from your schedule?",
        # Focus tab
        "lbl_presets": "Presets:",
        "phase_work": "Work Session",
        "phase_rest": "Short Rest",
        "phase_long": "Long Rest",
        "lbl_linked_none": "Linked block: None (click 'Focus' on any schedule block)",
        "lbl_linked": "Linked block: {title}",
        "btn_start": "▶ Start",
        "btn_pause": "⏸ Pause",
        "btn_reset": "↺ Reset",
        "btn_skip": "⏭ Switch Work/Rest",
        "chk_window_lock": "🔒 Focus Window Lock (pick allowed window when starting Work)",
        "lbl_work_dur": "Work Duration:",
        "lbl_short_rest": "Short Rest:",
        "lbl_long_rest": "Long Rest:",
        "lbl_cycles": "Cycles before Long Rest:",
        "btn_fit_prayer": "Fit before {prayer} ({mins}m — ends 5m before adhan)",
        # Streaks tab
        "streak_summary": "Current Streak (≥60%): {cur} days  •  Best: {best} days  •  Total Focus: {focus} min",
        "hm_title": "Last 30 Days (click any day to open it)",
        "lbl_activity_log": "Activity Log:",
        "ph_log_search": "Filter notes (e.g. SprechCard, Rocket League, uni)...",
        "no_notes": "No activity notes recorded yet.",
        # Settings tab
        "card_notifications": "Notifications & Sound",
        "chk_notif": "Enable Desktop Notifications",
        "lbl_lead_time": "Notification Lead Time:",
        "chk_rl": "Critical Alert at Rocket League Cutoff",
        "chk_sound": "Enable Audio Chimes",
        "chk_tray": "Minimize to System Tray on Close",
        "btn_test_notif": "Test Notification & Sound",
        "card_offsets": "Local Mosque Offsets (minutes)",
        "card_location": "Location & Prayer Calculation",
        "lbl_current_loc": "Current: {city}, {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "Auto-Detect Location",
        "ph_city_search": "Search city (e.g. Amman, Istanbul, Cairo)...",
        "btn_search": "Search",
        "lbl_method": "Calculation Method:",
        "lbl_school": "Juristic School (Asr):",
        "lbl_high_lat": "High-Latitude Rule:",
        "lbl_language": "Language:",
        "lang_restart_title": "Language Changed",
        "lang_restart_body": "Please restart the application to apply the new language and layout direction completely.",
        "card_updates": "Updates (GitHub Releases)",
        "lbl_version": "Current Version: v{version}",
        "lbl_repo": "GitHub Repo:",
        "chk_auto_update": "Auto-check for updates on startup",
        "btn_check_update": "Check for Updates",
        "btn_rollback": "Rollback Previous Version",
        "card_backup": "Backup & Data",
        "btn_export": "Export JSON",
        "btn_import": "Import JSON",
        # Update banner / dialog
        "update_available": "Update available: v{version}",
        "btn_release_notes": "Release Notes",
        "btn_update_restart": "Update & Restart",
        "btn_dismiss": "Dismiss",
        "updating": "Downloading and installing update...",
        # System tray
        "tray_open": "Open Schedule",
        "tray_timer": "Focus Timer",
        "tray_quit": "Quit",
        # Content Guard
        "guard_title": "Content Guard",
        "guard_refresh": "Refresh Status",
        "guard_apply": "Apply Protection",
        "guard_remove": "Remove Protection",
    },
    "ar": {
        # App / Hero / Mini timer
        "app_title": "{city} — جدول مرتبط بمواقيت الصلاة",
        "hero_loading": "جارٍ تحميل الجدول...",
        "hero_now": "الآن: {title}  (متبقٍ {rem} د)",
        "hero_now_free": "الآن: وقت حر / استراحة انتقالية",
        "hero_next": "التالي: {title} بعد {eta} ({time})",
        "hero_done": "اكتملت جميع المهام المجدولة لهذا اليوم.",
        "mini_open_timer": "فتح المؤقت",
        # Tabs
        "tab_schedule": "الجدول",
        "tab_focus": "مؤقت التركيز",
        "tab_streaks": "الاستمرارية والسجل",
        "tab_settings": "الإعدادات",
        "tab_prelock": "🔒 مساحات العمل المقيدة",
        "tab_guard": "🛡️ حارس المحتوى",
        # Prayers
        "prayer_Fajr": "الفجر",
        "prayer_Sunrise": "الشروق",
        "prayer_Dhuhr": "الظهر",
        "prayer_Asr": "العصر",
        "prayer_Maghrib": "المغرب",
        "prayer_Isha": "العشاء",
        "prayer_Bedtime": "وقت النوم",
        # Schedule tab
        "btn_today": "اليوم",
        "btn_add_task": "+ إضافة مهمة",
        "mode_auto": "تلقائي (حسب اليوم)",
        "mode_uni": "إجبار يوم جامعة (الإثنين)",
        "mode_open": "إجبار يوم مفتوح (الثلاثاء)",
        "season_winter": "الشتاء",
        "season_spring": "الربيع / الخريف",
        "season_summer": "الصيف",
        "src_live": "مباشر (API)",
        "src_offline": "فلكي دون اتصال",
        "lbl_reflection": "تأمل اليوم:",
        "ph_reflection": "ما الذي سار بشكل جيد اليوم؟ وما الذي ستُصلحه غدًا؟",
        "btn_compact": "عرض مضغوط",
        "btn_now": "الانتقال إلى الآن",
        "badge_prayer": "صلاة",
        "badge_fixed": "ثابت",
        "badge_overlap": "تعارض",
        "badge_today": "اليوم فقط",
        "btn_focus": "تركيز",
        "ph_note": "أضف ملاحظة سريعة...",
        "rec_move_today": "نقل لليوم",
        "rec_move_perm": "نقل بشكل دائم",
        "rec_dismiss": "تجاهل",
        "collision_title": "تعارضات الجدول ({count})",
        "no_tasks": "لا توجد مهام مجدولة لهذا اليوم.",
        "confirm_delete_title": "حذف المهمة",
        "confirm_delete_body": "هل تريد حذف '{title}' من جدولك؟",
        # Focus tab
        "lbl_presets": "الإعدادات المسبقة:",
        "phase_work": "جلسة عمل",
        "phase_rest": "استراحة قصيرة",
        "phase_long": "استراحة طويلة",
        "lbl_linked_none": "المهمة المرتبطة: لا توجد (اضغط «تركيز» على أي مهمة)",
        "lbl_linked": "المهمة المرتبطة: {title}",
        "btn_start": "▶ بدء",
        "btn_pause": "⏸ إيقاف مؤقت",
        "btn_reset": "↺ إعادة ضبط",
        "btn_skip": "⏭ تبديل عمل/استراحة",
        "chk_window_lock": "🔒 قفل نافذة التركيز (اختيار النافذة المسموحة عند بدء العمل)",
        "lbl_work_dur": "مدة العمل:",
        "lbl_short_rest": "الاستراحة القصيرة:",
        "lbl_long_rest": "الاستراحة الطويلة:",
        "lbl_cycles": "الدورات قبل الاستراحة الطويلة:",
        "btn_fit_prayer": "ملاءمة قبل {prayer} ({mins} د — ينتهي قبل الأذان بـ 5 د)",
        # Streaks tab
        "streak_summary": "السلسلة الحالية (≥60%): {cur} يومًا  •  الأفضل: {best} يومًا  •  إجمالي التركيز: {focus} د",
        "hm_title": "آخر 30 يومًا (اضغط على أي يوم لفتحه)",
        "lbl_activity_log": "سجل النشاط:",
        "ph_log_search": "تصفية الملاحظات (مثل: SprechCard، Rocket League، جامعة)...",
        "no_notes": "لا توجد ملاحظات نشاط مسجلة بعد.",
        # Settings tab
        "card_notifications": "الإشعارات والصوت",
        "chk_notif": "تفعيل إشعارات سطح المكتب",
        "lbl_lead_time": "التنبيه المسبق قبل الموعد:",
        "chk_rl": "تنبيه حرج عند وقت إيقاف Rocket League",
        "chk_sound": "تفعيل التنبيهات الصوتية",
        "chk_tray": "التصغير إلى شريط النظام عند الإغلاق",
        "btn_test_notif": "اختبار الإشعار والصوت",
        "card_offsets": "فروقات المسجد المحلي (بالدقائق)",
        "card_location": "الموقع وحساب مواقيت الصلاة",
        "lbl_current_loc": "الحالي: {city}، {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "اكتشاف الموقع تلقائيًا",
        "ph_city_search": "ابحث عن مدينة (مثل: عمّان، إسطنبول، القاهرة)...",
        "btn_search": "بحث",
        "lbl_method": "طريقة الحساب:",
        "lbl_school": "المذهب الفقهي (العصر):",
        "lbl_high_lat": "قاعدة خطوط العرض العليا:",
        "lbl_language": "اللغة:",
        "lang_restart_title": "تم تغيير اللغة",
        "lang_restart_body": "يرجى إعادة تشغيل التطبيق لتطبيق اللغة واتجاه الواجهة الجديدَين بالكامل.",
        "card_updates": "التحديثات (إصدارات GitHub)",
        "lbl_version": "الإصدار الحالي: v{version}",
        "lbl_repo": "مستودع GitHub:",
        "chk_auto_update": "التحقق التلقائي من التحديثات عند التشغيل",
        "btn_check_update": "التحقق من التحديثات",
        "btn_rollback": "الرجوع إلى الإصدار السابق",
        "card_backup": "النسخ الاحتياطي والبيانات",
        "btn_export": "تصدير JSON",
        "btn_import": "استيراد JSON",
        # Update banner / dialog
        "update_available": "تحديث متاح: v{version}",
        "btn_release_notes": "ملاحظات الإصدار",
        "btn_update_restart": "تحديث وإعادة تشغيل",
        "btn_dismiss": "تجاهل",
        "updating": "جارٍ تنزيل التحديث وتثبيته...",
        # System tray
        "tray_open": "فتح الجدول",
        "tray_timer": "مؤقت التركيز",
        "tray_quit": "إنهاء",
        # Content Guard
        "guard_title": "حارس المحتوى",
        "guard_refresh": "تحديث الحالة",
        "guard_apply": "تطبيق الحماية",
        "guard_remove": "إزالة الحماية",
    },
    "de": {
        # App / Hero / Mini timer
        "app_title": "{city} — Gebetsorientierter Zeitplan",
        "hero_loading": "Zeitplan wird geladen...",
        "hero_now": "JETZT: {title}  (noch {rem} Min.)",
        "hero_now_free": "JETZT: Freie Zeit / Übergang",
        "hero_next": "NÄCHSTES: {title} in {eta} ({time})",
        "hero_done": "Alle geplanten Blöcke für heute sind erledigt.",
        "mini_open_timer": "Timer öffnen",
        # Tabs
        "tab_schedule": "Zeitplan",
        "tab_focus": "Fokus-Timer",
        "tab_streaks": "Serien & Verlauf",
        "tab_settings": "Einstellungen",
        "tab_prelock": "🔒 Pre-Lock-Arbeitsbereiche",
        "tab_guard": "🛡️ Inhaltsschutz",
        # Prayers
        "prayer_Fajr": "Fadschr",
        "prayer_Sunrise": "Sonnenaufgang",
        "prayer_Dhuhr": "Dhuhr",
        "prayer_Asr": "Assr",
        "prayer_Maghrib": "Maghrib",
        "prayer_Isha": "Ischa",
        "prayer_Bedtime": "Schlafenszeit",
        # Schedule tab
        "btn_today": "Heute",
        "btn_add_task": "+ Aufgabe",
        "mode_auto": "Auto (nach Wochentag)",
        "mode_uni": "Uni-Tag erzwingen (Mo)",
        "mode_open": "Freier Tag erzwingen (Di)",
        "season_winter": "Winter",
        "season_spring": "Frühling / Herbst",
        "season_summer": "Sommer",
        "src_live": "Live-API",
        "src_offline": "Solar offline",
        "lbl_reflection": "Reflexion:",
        "ph_reflection": "Was lief heute gut? Was willst du morgen verbessern?",
        "btn_compact": "Kompaktansicht",
        "btn_now": "Zu Jetzt springen",
        "badge_prayer": "Gebet",
        "badge_fixed": "Fix",
        "badge_overlap": "Konflikt",
        "badge_today": "Nur heute",
        "btn_focus": "Fokus",
        "ph_note": "Kurze Notiz hinzufügen...",
        "rec_move_today": "Für heute verschieben",
        "rec_move_perm": "Dauerhaft verschieben",
        "rec_dismiss": "Verwerfen",
        "collision_title": "Zeitplankonflikte ({count})",
        "no_tasks": "Für diesen Tag sind keine Aufgaben geplant.",
        "confirm_delete_title": "Aufgabe löschen",
        "confirm_delete_body": "„{title}“ aus dem Zeitplan löschen?",
        # Focus tab
        "lbl_presets": "Vorlagen:",
        "phase_work": "Arbeitssitzung",
        "phase_rest": "Kurze Pause",
        "phase_long": "Lange Pause",
        "lbl_linked_none": "Verknüpfter Block: Keiner (klicke auf „Fokus“ bei einem Block)",
        "lbl_linked": "Verknüpfter Block: {title}",
        "btn_start": "▶ Start",
        "btn_pause": "⏸ Pause",
        "btn_reset": "↺ Zurücksetzen",
        "btn_skip": "⏭ Arbeit/Pause wechseln",
        "chk_window_lock": "🔒 Fokus-Fenstersperre (erlaubtes Fenster beim Arbeitsstart wählen)",
        "lbl_work_dur": "Arbeitsdauer:",
        "lbl_short_rest": "Kurze Pause:",
        "lbl_long_rest": "Lange Pause:",
        "lbl_cycles": "Zyklen vor langer Pause:",
        "btn_fit_prayer": "Vor {prayer} einpassen ({mins} Min. — endet 5 Min. vor dem Adhan)",
        # Streaks tab
        "streak_summary": "Aktuelle Serie (≥60%): {cur} Tage  •  Beste: {best} Tage  •  Gesamtfokus: {focus} Min.",
        "hm_title": "Letzte 30 Tage (Tag anklicken, um ihn zu öffnen)",
        "lbl_activity_log": "Aktivitätsprotokoll:",
        "ph_log_search": "Notizen filtern (z. B. SprechCard, Rocket League, Uni)...",
        "no_notes": "Noch keine Aktivitätsnotizen vorhanden.",
        # Settings tab
        "card_notifications": "Benachrichtigungen & Ton",
        "chk_notif": "Desktop-Benachrichtigungen aktivieren",
        "lbl_lead_time": "Vorlaufzeit für Erinnerungen:",
        "chk_rl": "Kritische Warnung beim Rocket-League-Ende",
        "chk_sound": "Signaltöne aktivieren",
        "chk_tray": "Beim Schließen in den Infobereich minimieren",
        "btn_test_notif": "Benachrichtigung & Ton testen",
        "card_offsets": "Lokale Moschee-Abweichungen (Minuten)",
        "card_location": "Standort & Gebetszeitenberechnung",
        "lbl_current_loc": "Aktuell: {city}, {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "Standort automatisch erkennen",
        "ph_city_search": "Stadt suchen (z. B. Amman, Berlin, Istanbul)...",
        "btn_search": "Suchen",
        "lbl_method": "Berechnungsmethode:",
        "lbl_school": "Rechtsschule (Assr):",
        "lbl_high_lat": "Regel für hohe Breitengrade:",
        "lbl_language": "Sprache:",
        "lang_restart_title": "Sprache geändert",
        "lang_restart_body": "Bitte starte die App neu, um die neue Sprache und Ausrichtung vollständig anzuwenden.",
        "card_updates": "Updates (GitHub Releases)",
        "lbl_version": "Aktuelle Version: v{version}",
        "lbl_repo": "GitHub-Repository:",
        "chk_auto_update": "Beim Start automatisch nach Updates suchen",
        "btn_check_update": "Nach Updates suchen",
        "btn_rollback": "Vorherige Version wiederherstellen",
        "card_backup": "Sicherung & Daten",
        "btn_export": "JSON exportieren",
        "btn_import": "JSON importieren",
        # Update banner / dialog
        "update_available": "Update verfügbar: v{version}",
        "btn_release_notes": "Versionshinweise",
        "btn_update_restart": "Aktualisieren & neu starten",
        "btn_dismiss": "Schließen",
        "updating": "Update wird heruntergeladen und installiert...",
        # System tray
        "tray_open": "Zeitplan öffnen",
        "tray_timer": "Fokus-Timer",
        "tray_quit": "Beenden",
        # Content Guard
        "guard_title": "Inhaltsschutz",
        "guard_refresh": "Status aktualisieren",
        "guard_apply": "Schutz aktivieren",
        "guard_remove": "Schutz entfernen",
    },
    "tr": {
        # App / Hero / Mini timer
        "app_title": "{city} — Namaz Odaklı Günlük Plan",
        "hero_loading": "Plan yükleniyor...",
        "hero_now": "ŞİMDİ: {title}  ({rem} dk kaldı)",
        "hero_now_free": "ŞİMDİ: Serbest / Geçiş Zamanı",
        "hero_next": "SIRADAKİ: {title} — {eta} sonra ({time})",
        "hero_done": "Bugün için planlanan tüm bloklar tamamlandı.",
        "mini_open_timer": "Zamanlayıcıyı Aç",
        # Tabs
        "tab_schedule": "Program",
        "tab_focus": "Odak Zamanlayıcı",
        "tab_streaks": "Seri ve Kayıtlar",
        "tab_settings": "Ayarlar",
        "tab_prelock": "🔒 Ön Kilit Çalışma Alanları",
        "tab_guard": "🛡️ İçerik Koruması",
        # Prayers
        "prayer_Fajr": "Fecir",
        "prayer_Sunrise": "Güneş",
        "prayer_Dhuhr": "Öğle",
        "prayer_Asr": "İkindi",
        "prayer_Maghrib": "Akşam",
        "prayer_Isha": "Yatsı",
        "prayer_Bedtime": "Uyku Vakti",
        # Schedule tab
        "btn_today": "Bugün",
        "btn_add_task": "+ Görev Ekle",
        "mode_auto": "Otomatik (Güne Göre)",
        "mode_uni": "Üniversite Günü Zorla (Pzt)",
        "mode_open": "Serbest Gün Zorla (Sal)",
        "season_winter": "Kış",
        "season_spring": "İlkbahar / Sonbahar",
        "season_summer": "Yaz",
        "src_live": "Canlı API",
        "src_offline": "Çevrimdışı Hesap",
        "lbl_reflection": "Değerlendirme:",
        "ph_reflection": "Bugün neler iyi gitti? Yarın neyi geliştireceksin?",
        "btn_compact": "Sıkışık Görünüm",
        "btn_now": "Şimdiye Git",
        "badge_prayer": "Namaz",
        "badge_fixed": "Sabit",
        "badge_overlap": "Çakışma",
        "badge_today": "Sadece Bugün",
        "btn_focus": "Odaklan",
        "ph_note": "Kısa bir not ekle...",
        "rec_move_today": "Bugün İçin Taşı",
        "rec_move_perm": "Kalıcı Olarak Taşı",
        "rec_dismiss": "Kapat",
        "collision_title": "Program Çakışmaları ({count})",
        "no_tasks": "Bu gün için planlanmış görev yok.",
        "confirm_delete_title": "Görevi Sil",
        "confirm_delete_body": "'{title}' programından silinsin mi?",
        # Focus tab
        "lbl_presets": "Hazır Ayarlar:",
        "phase_work": "Çalışma Oturumu",
        "phase_rest": "Kısa Mola",
        "phase_long": "Uzun Mola",
        "lbl_linked_none": "Bağlı blok: Yok (herhangi bir blokta 'Odaklan'a tıklayın)",
        "lbl_linked": "Bağlı blok: {title}",
        "btn_start": "▶ Başlat",
        "btn_pause": "⏸ Duraklat",
        "btn_reset": "↺ Sıfırla",
        "btn_skip": "⏭ Çalışma/Mola Geçişi",
        "chk_window_lock": "🔒 Odak Pencere Kilidi (çalışmaya başlarken izin verilen pencereyi seç)",
        "lbl_work_dur": "Çalışma Süresi:",
        "lbl_short_rest": "Kısa Mola:",
        "lbl_long_rest": "Uzun Mola:",
        "lbl_cycles": "Uzun Mola Öncesi Döngü:",
        "btn_fit_prayer": "{prayer} vaktine sığdır ({mins} dk — ezandan 5 dk önce biter)",
        # Streaks tab
        "streak_summary": "Güncel Seri (≥%60): {cur} gün  •  En İyi: {best} gün  •  Toplam Odak: {focus} dk",
        "hm_title": "Son 30 Gün (açmak için bir güne tıklayın)",
        "lbl_activity_log": "Etkinlik Kaydı:",
        "ph_log_search": "Notları filtrele (ör. SprechCard, Rocket League, uni)...",
        "no_notes": "Henüz kaydedilmiş etkinlik notu yok.",
        # Settings tab
        "card_notifications": "Bildirimler ve Ses",
        "chk_notif": "Masaüstü Bildirimlerini Etkinleştir",
        "lbl_lead_time": "Bildirim Ön Süresi:",
        "chk_rl": "Rocket League Bitiş Saatinde Kritik Uyarı",
        "chk_sound": "Uyarı Seslerini Etkinleştir",
        "chk_tray": "Kapatırken Sistem Tepsisine Küçült",
        "btn_test_notif": "Bildirim ve Sesi Dene",
        "card_offsets": "Yerel Cami Farkları (dakika)",
        "card_location": "Konum ve Namaz Vakti Hesaplama",
        "lbl_current_loc": "Mevcut: {city}, {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "Konumu Otomatik Algıla",
        "ph_city_search": "Şehir ara (ör. Amman, İstanbul, Ankara)...",
        "btn_search": "Ara",
        "lbl_method": "Hesaplama Yöntemi:",
        "lbl_school": "Mezhep (İkindi):",
        "lbl_high_lat": "Yüksek Enlem Kuralı:",
        "lbl_language": "Dil:",
        "lang_restart_title": "Dil Değiştirildi",
        "lang_restart_body": "Yeni dili ve düzen yönünü tamamen uygulamak için lütfen uygulamayı yeniden başlatın.",
        "card_updates": "Güncellemeler (GitHub Sürümleri)",
        "lbl_version": "Mevcut Sürüm: v{version}",
        "lbl_repo": "GitHub Deposu:",
        "chk_auto_update": "Başlangıçta güncellemeleri otomatik kontrol et",
        "btn_check_update": "Güncellemeleri Kontrol Et",
        "btn_rollback": "Önceki Sürüme Dön",
        "card_backup": "Yedekleme ve Veriler",
        "btn_export": "JSON Dışa Aktar",
        "btn_import": "JSON İçe Aktar",
        # Update banner / dialog
        "update_available": "Güncelleme mevcut: v{version}",
        "btn_release_notes": "Sürüm Notları",
        "btn_update_restart": "Güncelle ve Yeniden Başlat",
        "btn_dismiss": "Kapat",
        "updating": "Güncelleme indiriliyor ve kuruluyor...",
        # System tray
        "tray_open": "Programı Aç",
        "tray_timer": "Odak Zamanlayıcı",
        "tray_quit": "Çıkış",
        # Content Guard
        "guard_title": "İçerik Koruması",
        "guard_refresh": "Durumu Yenile",
        "guard_apply": "Korumayı Uygula",
        "guard_remove": "Korumayı Kaldır",
    },
    "fr": {
        # App / Hero / Mini timer
        "app_title": "{city} — Planning calé sur les prières",
        "hero_loading": "Chargement du planning...",
        "hero_now": "MAINTENANT : {title}  ({rem} min restantes)",
        "hero_now_free": "MAINTENANT : Temps libre / Transition",
        "hero_next": "SUIVANT : {title} dans {eta} ({time})",
        "hero_done": "Tous les blocs prévus pour aujourd’hui sont terminés.",
        "mini_open_timer": "Ouvrir le minuteur",
        # Tabs
        "tab_schedule": "Planning",
        "tab_focus": "Minuteur Focus",
        "tab_streaks": "Séries & Journal",
        "tab_settings": "Paramètres",
        "tab_prelock": "🔒 Espaces pré-verrouillés",
        "tab_guard": "🛡️ Contrôle de contenu",
        # Prayers
        "prayer_Fajr": "Fajr",
        "prayer_Sunrise": "Lever du soleil",
        "prayer_Dhuhr": "Dhuhr",
        "prayer_Asr": "Asr",
        "prayer_Maghrib": "Maghrib",
        "prayer_Isha": "Isha",
        "prayer_Bedtime": "Coucher",
        # Schedule tab
        "btn_today": "Aujourd’hui",
        "btn_add_task": "+ Ajouter une tâche",
        "mode_auto": "Auto (selon le jour)",
        "mode_uni": "Forcer jour fac (lun.)",
        "mode_open": "Forcer jour libre (mar.)",
        "season_winter": "Hiver",
        "season_spring": "Printemps / Automne",
        "season_summer": "Été",
        "src_live": "API en direct",
        "src_offline": "Calcul solaire hors ligne",
        "lbl_reflection": "Bilan :",
        "ph_reflection": "Qu’est-ce qui s’est bien passé aujourd’hui ? Que corriger demain ?",
        "btn_compact": "Vue compacte",
        "btn_now": "Aller à maintenant",
        "badge_prayer": "Prière",
        "badge_fixed": "Fixe",
        "badge_overlap": "Conflit",
        "badge_today": "Aujourd’hui seul.",
        "btn_focus": "Focus",
        "ph_note": "Ajouter une note rapide...",
        "rec_move_today": "Déplacer aujourd’hui",
        "rec_move_perm": "Déplacer définitivement",
        "rec_dismiss": "Ignorer",
        "collision_title": "Conflits de planning ({count})",
        "no_tasks": "Aucune tâche prévue pour ce jour.",
        "confirm_delete_title": "Supprimer la tâche",
        "confirm_delete_body": "Supprimer « {title} » de votre planning ?",
        # Focus tab
        "lbl_presets": "Préréglages :",
        "phase_work": "Session de travail",
        "phase_rest": "Pause courte",
        "phase_long": "Pause longue",
        "lbl_linked_none": "Bloc lié : Aucun (cliquez sur « Focus » sur un bloc)",
        "lbl_linked": "Bloc lié : {title}",
        "btn_start": "▶ Démarrer",
        "btn_pause": "⏸ Pause",
        "btn_reset": "↺ Réinitialiser",
        "btn_skip": "⏭ Basculer Travail/Pause",
        "chk_window_lock": "🔒 Verrouillage de fenêtre (choisir la fenêtre autorisée au démarrage)",
        "lbl_work_dur": "Durée de travail :",
        "lbl_short_rest": "Pause courte :",
        "lbl_long_rest": "Pause longue :",
        "lbl_cycles": "Cycles avant pause longue :",
        "btn_fit_prayer": "Caler avant {prayer} ({mins} min — fin 5 min avant l’adhan)",
        # Streaks tab
        "streak_summary": "Série actuelle (≥60 %) : {cur} j  •  Record : {best} j  •  Focus total : {focus} min",
        "hm_title": "30 derniers jours (cliquez sur un jour pour l’ouvrir)",
        "lbl_activity_log": "Journal d’activité :",
        "ph_log_search": "Filtrer les notes (ex. SprechCard, Rocket League, fac)...",
        "no_notes": "Aucune note d’activité enregistrée pour le moment.",
        # Settings tab
        "card_notifications": "Notifications et son",
        "chk_notif": "Activer les notifications bureau",
        "lbl_lead_time": "Délai avant notification :",
        "chk_rl": "Alerte critique à l’heure d’arrêt Rocket League",
        "chk_sound": "Activer les alertes sonores",
        "chk_tray": "Réduire dans la zone de notification à la fermeture",
        "btn_test_notif": "Tester la notification et le son",
        "card_offsets": "Décalages de la mosquée locale (minutes)",
        "card_location": "Localisation et calcul des prières",
        "lbl_current_loc": "Actuel : {city}, {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "Détecter la position",
        "ph_city_search": "Rechercher une ville (ex. Amman, Paris, Tunis)...",
        "btn_search": "Rechercher",
        "lbl_method": "Méthode de calcul :",
        "lbl_school": "École juridique (Asr) :",
        "lbl_high_lat": "Règle hautes latitudes :",
        "lbl_language": "Langue :",
        "lang_restart_title": "Langue modifiée",
        "lang_restart_body": "Veuillez redémarrer l’application pour appliquer entièrement la nouvelle langue et son sens d’affichage.",
        "card_updates": "Mises à jour (GitHub Releases)",
        "lbl_version": "Version actuelle : v{version}",
        "lbl_repo": "Dépôt GitHub :",
        "chk_auto_update": "Vérifier automatiquement les mises à jour au démarrage",
        "btn_check_update": "Vérifier les mises à jour",
        "btn_rollback": "Revenir à la version précédente",
        "card_backup": "Sauvegarde et données",
        "btn_export": "Exporter JSON",
        "btn_import": "Importer JSON",
        # Update banner / dialog
        "update_available": "Mise à jour disponible : v{version}",
        "btn_release_notes": "Notes de version",
        "btn_update_restart": "Mettre à jour et redémarrer",
        "btn_dismiss": "Ignorer",
        "updating": "Téléchargement et installation de la mise à jour...",
        # System tray
        "tray_open": "Ouvrir le planning",
        "tray_timer": "Minuteur Focus",
        "tray_quit": "Quitter",
        # Content Guard
        "guard_title": "Contrôle de contenu",
        "guard_refresh": "Actualiser le statut",
        "guard_apply": "Activer la protection",
        "guard_remove": "Retirer la protection",
    },
    "id": {
        # App / Hero / Mini timer
        "app_title": "{city} — Jadwal Berbasis Waktu Salat",
        "hero_loading": "Memuat jadwal...",
        "hero_now": "SEKARANG: {title}  (sisa {rem} mnt)",
        "hero_now_free": "SEKARANG: Waktu Luang / Transisi",
        "hero_next": "BERIKUTNYA: {title} dalam {eta} ({time})",
        "hero_done": "Semua blok terjadwal hari ini telah selesai.",
        "mini_open_timer": "Buka Timer",
        # Tabs
        "tab_schedule": "Jadwal",
        "tab_focus": "Timer Fokus",
        "tab_streaks": "Streak & Log",
        "tab_settings": "Pengaturan",
        "tab_prelock": "🔒 Ruang Kerja Pra-Kunci",
        "tab_guard": "🛡️ Penjaga Konten",
        # Prayers
        "prayer_Fajr": "Subuh",
        "prayer_Sunrise": "Syuruq",
        "prayer_Dhuhr": "Dzuhur",
        "prayer_Asr": "Ashar",
        "prayer_Maghrib": "Maghrib",
        "prayer_Isha": "Isya",
        "prayer_Bedtime": "Waktu Tidur",
        # Schedule tab
        "btn_today": "Hari Ini",
        "btn_add_task": "+ Tambah Tugas",
        "mode_auto": "Otomatis (Sesuai Hari)",
        "mode_uni": "Paksa Hari Kuliah (Sen)",
        "mode_open": "Paksa Hari Bebas (Sel)",
        "season_winter": "Musim Dingin",
        "season_spring": "Musim Semi / Gugur",
        "season_summer": "Musim Panas",
        "src_live": "API Langsung",
        "src_offline": "Solar Offline",
        "lbl_reflection": "Refleksi:",
        "ph_reflection": "Apa yang berjalan baik hari ini? Apa yang perlu diperbaiki besok?",
        "btn_compact": "Tampilan Ringkas",
        "btn_now": "Lompat ke Sekarang",
        "badge_prayer": "Salat",
        "badge_fixed": "Tetap",
        "badge_overlap": "Bentrok",
        "badge_today": "Hari Ini Saja",
        "btn_focus": "Fokus",
        "ph_note": "Tambah catatan singkat...",
        "rec_move_today": "Pindah Hari Ini",
        "rec_move_perm": "Pindah Permanen",
        "rec_dismiss": "Abaikan",
        "collision_title": "Bentrok Jadwal ({count})",
        "no_tasks": "Tidak ada tugas terjadwal untuk hari ini.",
        "confirm_delete_title": "Hapus Tugas",
        "confirm_delete_body": "Hapus '{title}' dari jadwal Anda?",
        # Focus tab
        "lbl_presets": "Preset:",
        "phase_work": "Sesi Kerja",
        "phase_rest": "Istirahat Pendek",
        "phase_long": "Istirahat Panjang",
        "lbl_linked_none": "Blok terkait: Tidak ada (klik 'Fokus' pada blok jadwal)",
        "lbl_linked": "Blok terkait: {title}",
        "btn_start": "▶ Mulai",
        "btn_pause": "⏸ Jeda",
        "btn_reset": "↺ Atur Ulang",
        "btn_skip": "⏭ Ganti Kerja/Istirahat",
        "chk_window_lock": "🔒 Kunci Jendela Fokus (pilih jendela yang diizinkan saat mulai Kerja)",
        "lbl_work_dur": "Durasi Kerja:",
        "lbl_short_rest": "Istirahat Pendek:",
        "lbl_long_rest": "Istirahat Panjang:",
        "lbl_cycles": "Siklus sebelum Istirahat Panjang:",
        "btn_fit_prayer": "Sesuaikan sebelum {prayer} ({mins} mnt — selesai 5 mnt sebelum azan)",
        # Streaks tab
        "streak_summary": "Streak Saat Ini (≥60%): {cur} hari  •  Terbaik: {best} hari  •  Total Fokus: {focus} mnt",
        "hm_title": "30 Hari Terakhir (klik hari mana saja untuk membuka)",
        "lbl_activity_log": "Log Aktivitas:",
        "ph_log_search": "Filter catatan (mis. SprechCard, Rocket League, kuliah)...",
        "no_notes": "Belum ada catatan aktivitas.",
        # Settings tab
        "card_notifications": "Notifikasi & Suara",
        "chk_notif": "Aktifkan Notifikasi Desktop",
        "lbl_lead_time": "Waktu Pengingat Sebelumnya:",
        "chk_rl": "Peringatan Kritis saat Batas Waktu Rocket League",
        "chk_sound": "Aktifkan Suara Pengingat",
        "chk_tray": "Minimalkan ke System Tray saat Ditutup",
        "btn_test_notif": "Uji Notifikasi & Suara",
        "card_offsets": "Penyesuaian Masjid Lokal (menit)",
        "card_location": "Lokasi & Perhitungan Waktu Salat",
        "lbl_current_loc": "Saat ini: {city}, {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "Deteksi Lokasi Otomatis",
        "ph_city_search": "Cari kota (mis. Amman, Jakarta, Istanbul)...",
        "btn_search": "Cari",
        "lbl_method": "Metode Perhitungan:",
        "lbl_school": "Mazhab (Ashar):",
        "lbl_high_lat": "Aturan Lintang Tinggi:",
        "lbl_language": "Bahasa:",
        "lang_restart_title": "Bahasa Diubah",
        "lang_restart_body": "Silakan mulai ulang aplikasi untuk menerapkan bahasa dan arah tata letak baru sepenuhnya.",
        "card_updates": "Pembaruan (GitHub Releases)",
        "lbl_version": "Versi Saat Ini: v{version}",
        "lbl_repo": "Repositori GitHub:",
        "chk_auto_update": "Periksa pembaruan otomatis saat aplikasi dibuka",
        "btn_check_update": "Periksa Pembaruan",
        "btn_rollback": "Kembali ke Versi Sebelumnya",
        "card_backup": "Cadangan & Data",
        "btn_export": "Ekspor JSON",
        "btn_import": "Impor JSON",
        # Update banner / dialog
        "update_available": "Pembaruan tersedia: v{version}",
        "btn_release_notes": "Catatan Rilis",
        "btn_update_restart": "Perbarui & Mulai Ulang",
        "btn_dismiss": "Tutup",
        "updating": "Mengunduh dan memasang pembaruan...",
        # System tray
        "tray_open": "Buka Jadwal",
        "tray_timer": "Timer Fokus",
        "tray_quit": "Keluar",
        # Content Guard
        "guard_title": "Penjaga Konten",
        "guard_refresh": "Segarkan Status",
        "guard_apply": "Terapkan Perlindungan",
        "guard_remove": "Hapus Perlindungan",
    },
    "ur": {
        # App / Hero / Mini timer
        "app_title": "{city} — نماز سے منسلک یومیہ شیڈول",
        "hero_loading": "شیڈول لوڈ ہو رہا ہے...",
        "hero_now": "ابھی: {title}  ({rem} منٹ باقی)",
        "hero_now_free": "ابھی: فارغ وقت / درمیانی وقفہ",
        "hero_next": "اگلا: {title} — {eta} بعد ({time})",
        "hero_done": "آج کے تمام طے شدہ کام مکمل ہو چکے ہیں۔",
        "mini_open_timer": "ٹائمر کھولیں",
        # Tabs
        "tab_schedule": "شیڈول",
        "tab_focus": "فوکس ٹائمر",
        "tab_streaks": "تسلسل اور ریکارڈ",
        "tab_settings": "ترتیبات",
        "tab_prelock": "🔒 پابند ورک اسپیسز",
        "tab_guard": "🛡️ مواد محافظ",
        # Prayers
        "prayer_Fajr": "فجر",
        "prayer_Sunrise": "طلوع آفتاب",
        "prayer_Dhuhr": "ظہر",
        "prayer_Asr": "عصر",
        "prayer_Maghrib": "مغرب",
        "prayer_Isha": "عشاء",
        "prayer_Bedtime": "سونے کا وقت",
        # Schedule tab
        "btn_today": "آج",
        "btn_add_task": "+ نیا کام",
        "mode_auto": "خودکار (دن کے مطابق)",
        "mode_uni": "یونیورسٹی کا دن لاگو کریں (پیر)",
        "mode_open": "فارغ دن لاگو کریں (منگل)",
        "season_winter": "سردیاں",
        "season_spring": "بہار / خزاں",
        "season_summer": "گرمیاں",
        "src_live": "لائیو API",
        "src_offline": "آف لائن حساب",
        "lbl_reflection": "جائزہ:",
        "ph_reflection": "آج کیا اچھا رہا؟ کل کیا بہتر کرنا ہے؟",
        "btn_compact": "مختصر منظر",
        "btn_now": "ابھی پر جائیں",
        "badge_prayer": "نماز",
        "badge_fixed": "مقرر",
        "badge_overlap": "تصادم",
        "badge_today": "صرف آج",
        "btn_focus": "فوکس",
        "ph_note": "مختصر نوٹ شامل کریں...",
        "rec_move_today": "آج منتقل کریں",
        "rec_move_perm": "مستقل منتقل کریں",
        "rec_dismiss": "مسترد کریں",
        "collision_title": "شیڈول تصادم ({count})",
        "no_tasks": "اس دن کے لیے کوئی کام مقرر نہیں ہے۔",
        "confirm_delete_title": "کام حذف کریں",
        "confirm_delete_body": "کیا آپ '{title}' کو اپنے شیڈول سے حذف کرنا چاہتے ہیں؟",
        # Focus tab
        "lbl_presets": "پری سیٹس:",
        "phase_work": "کام کا سیشن",
        "phase_rest": "مختصر وقفہ",
        "phase_long": "طویل وقفہ",
        "lbl_linked_none": "منسلک بلاک: کوئی نہیں (کسی بھی بلاک پر 'فوکس' دبائیں)",
        "lbl_linked": "منسلک بلاک: {title}",
        "btn_start": "▶ شروع کریں",
        "btn_pause": "⏸ روکیں",
        "btn_reset": "↺ ری سیٹ",
        "btn_skip": "⏭ کام/وقفہ تبدیل کریں",
        "chk_window_lock": "🔒 فوکس ونڈو لاک (کام شروع کرتے وقت اجازت یافتہ ونڈو منتخب کریں)",
        "lbl_work_dur": "کام کا دورانیہ:",
        "lbl_short_rest": "مختصر وقفہ:",
        "lbl_long_rest": "طویل وقفہ:",
        "lbl_cycles": "طویل وقفے سے پہلے ادوار:",
        "btn_fit_prayer": "{prayer} سے پہلے سموئیں ({mins} منٹ — اذان سے 5 منٹ پہلے ختم)",
        # Streaks tab
        "streak_summary": "موجودہ تسلسل (≥60%): {cur} دن  •  بہترین: {best} دن  •  کل فوکس: {focus} منٹ",
        "hm_title": "گزشتہ 30 دن (کھولنے کے لیے کسی دن پر کلک کریں)",
        "lbl_activity_log": "سرگرمی کا ریکارڈ:",
        "ph_log_search": "نوٹس تلاش کریں (مثلاً SprechCard، Rocket League، uni)...",
        "no_notes": "ابھی تک کوئی سرگرمی نوٹ درج نہیں ہے۔",
        # Settings tab
        "card_notifications": "اطلاعات اور آواز",
        "chk_notif": "ڈیسک ٹاپ اطلاعات فعال کریں",
        "lbl_lead_time": "اطلاع کا پیشگی وقت:",
        "chk_rl": "Rocket League کے اختتامی وقت پر اہم انتباہ",
        "chk_sound": "آواز والے الارم فعال کریں",
        "chk_tray": "بند کرنے پر سسٹم ٹرے میں چھوٹا کریں",
        "btn_test_notif": "اطلاع اور آواز آزمائیں",
        "card_offsets": "مقامی مسجد کا فرق (منٹوں میں)",
        "card_location": "مقام اور اوقاتِ نماز کا حساب",
        "lbl_current_loc": "موجودہ: {city}، {country} ({lat:.2f}, {lon:.2f}) • {tz}",
        "btn_autodetect": "مقام خودکار معلوم کریں",
        "ph_city_search": "شہر تلاش کریں (مثلاً عمان، لاہور، استنبول)...",
        "btn_search": "تلاش",
        "lbl_method": "حساب کا طریقہ:",
        "lbl_school": "فقہی مسلک (عصر):",
        "lbl_high_lat": "بلند عرض بلد کا اصول:",
        "lbl_language": "زبان:",
        "lang_restart_title": "زبان تبدیل ہو گئی",
        "lang_restart_body": "نئی زبان اور سمت کو مکمل طور پر لاگو کرنے کے لیے براہ کرم ایپ دوبارہ شروع کریں۔",
        "card_updates": "اپ ڈیٹس (GitHub ریلیزز)",
        "lbl_version": "موجودہ ورژن: v{version}",
        "lbl_repo": "GitHub ریپو:",
        "chk_auto_update": "آغاز پر اپ ڈیٹس کی خودکار جانچ کریں",
        "btn_check_update": "اپ ڈیٹس دیکھیں",
        "btn_rollback": "پچھلے ورژن پر واپس جائیں",
        "card_backup": "بیک اپ اور ڈیٹا",
        "btn_export": "JSON برآمد کریں",
        "btn_import": "JSON درآمد کریں",
        # Update banner / dialog
        "update_available": "اپ ڈیٹ دستیاب ہے: v{version}",
        "btn_release_notes": "ریلیز نوٹس",
        "btn_update_restart": "اپ ڈیٹ اور دوبارہ شروع کریں",
        "btn_dismiss": "بند کریں",
        "updating": "اپ ڈیٹ ڈاؤن لوڈ اور انسٹال ہو رہی ہے...",
        # System tray
        "tray_open": "شیڈول کھولیں",
        "tray_timer": "فوکس ٹائمر",
        "tray_quit": "باہر نکلیں",
        # Content Guard
        "guard_title": "مواد محافظ",
        "guard_refresh": "حالت تازہ کریں",
        "guard_apply": "تحفظ لاگو کریں",
        "guard_remove": "تحفظ ہٹائیں",
    },
}


class _MissingPlaceholder:
    """Sentinel preserving unresolved format placeholders (including specs)."""

    def __init__(self, key: str) -> None:
        self._key = key

    def __format__(self, format_spec: str) -> str:
        if format_spec:
            return f"{{{self._key}:{format_spec}}}"
        return f"{{{self._key}}}"

    def __str__(self) -> str:
        return f"{{{self._key}}}"


class _SafeFormatDict(dict):
    """Dict returning a placeholder sentinel instead of raising KeyError."""

    def __missing__(self, key: str) -> _MissingPlaceholder:
        return _MissingPlaceholder(key)


def _normalize_language(lang_code: str | None) -> str:
    """Return a validated supported language code, defaulting to 'en'."""
    if not isinstance(lang_code, str):
        return "en"
    code = lang_code.strip().lower()
    return code if code in _SUPPORTED_CODES else "en"


def set_language(lang_code: str) -> str:
    """Set the active module language (falling back to 'en' if unsupported)."""
    global _ACTIVE_LANGUAGE
    _ACTIVE_LANGUAGE = _normalize_language(lang_code)
    return _ACTIVE_LANGUAGE


def get_language() -> str:
    """Return the currently active language code."""
    return _ACTIVE_LANGUAGE


def is_rtl(lang_code: str | None = None) -> bool:
    """Return True if the given (or active) language is right-to-left."""
    code = _ACTIVE_LANGUAGE if lang_code is None else _normalize_language(lang_code)
    return code in RTL_LANGUAGES


def tr(key: str, **kwargs: Any) -> str:
    """Translate `key` in the active language with safe placeholder formatting.

    Lookup order: active language -> 'en' -> `key`.
    """
    active_map = TRANSLATIONS.get(_ACTIVE_LANGUAGE, TRANSLATIONS["en"])
    template = active_map.get(key)
    if not template:
        template = TRANSLATIONS["en"].get(key, key)
    if not kwargs:
        return template
    try:
        return template.format_map(_SafeFormatDict(kwargs))
    except (KeyError, ValueError, TypeError, IndexError):
        return template


def tr_prayer(prayer_name: str, lang_code: str | None = None) -> str:
    """Translate a prayer/anchor name (Fajr, Sunrise, Dhuhr, Asr, Maghrib, Isha, Bedtime)."""
    if not isinstance(prayer_name, str):
        return str(prayer_name)
    code = _ACTIVE_LANGUAGE if lang_code is None else _normalize_language(lang_code)
    lang_map = TRANSLATIONS.get(code, TRANSLATIONS["en"])
    en_map = TRANSLATIONS["en"]
    for candidate in (f"prayer_{prayer_name}", f"prayer_{prayer_name.strip().capitalize()}"):
        value = lang_map.get(candidate) or en_map.get(candidate)
        if value:
            return value
    return prayer_name


def apply_qt_layout_direction(app_or_widget: Any = None, lang_code: str | None = None) -> None:
    """Apply Qt layout direction (RTL/LTR) to a QApplication or QWidget.

    Gracefully no-ops if PyQt6 is unavailable or if no target/QApplication exists.
    """
    try:
        from PyQt6.QtCore import Qt
    except Exception:
        return

    target = app_or_widget
    if target is None:
        try:
            from PyQt6.QtWidgets import QApplication
        except Exception:
            return
        target = QApplication.instance()
        if target is None:
            return

    direction = (
        Qt.LayoutDirection.RightToLeft if is_rtl(lang_code) else Qt.LayoutDirection.LeftToRight
    )
    setter = getattr(target, "setLayoutDirection", None)
    if callable(setter):
        setter(direction)


__all__ = [
    "SUPPORTED_LANGUAGES",
    "RTL_LANGUAGES",
    "TRANSLATIONS",
    "set_language",
    "get_language",
    "is_rtl",
    "tr",
    "tr_prayer",
    "apply_qt_layout_direction",
]
