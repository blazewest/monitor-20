# Server Monitor mobile app

Flutter client for the Odoo `check_erro` module. The first release shows server
availability, last update time, CPU, RAM, disk usage, and disks over 80%.

## Requirements

- Flutter SDK with Android and iOS platform support
- An Odoo instance with the `check_erro` module installed
- An Odoo internal user with access to the `telegraf.data` model
- HTTPS for the Odoo server (plain HTTP is accepted only for loopback development)

## Run

From this directory, generate the Android/iOS runner files with Flutter if they
are not present, then fetch dependencies and run the app:

```shell
flutter create --platforms=android,ios --project-name server_monitor_app .
flutter pub get
flutter run
```

For Android release builds, add
`<uses-permission android:name="android.permission.INTERNET" />` to
`android/app/src/main/AndroidManifest.xml`. Building or signing the iOS app
requires macOS and Xcode.

Sign in with the Odoo server URL, database name, and an Odoo account. The app
stores only the session cookie and connection settings using secure storage; it
does not save the password or embed the Telegraf ingestion/API keys.

The authenticated, read-only endpoint is `GET /api/mobile/servers`. Odoo
permissions and record rules apply to the signed-in user.
