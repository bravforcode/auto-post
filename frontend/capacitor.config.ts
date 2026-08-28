import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.bravforcode.autopost',
  appName: 'Auto-Post',
  webDir: 'dist',
  server: {
    // In dev, Capacitor can point at Vite's dev server for live reload.
    // In prod, it serves from webDir (dist/).
    // url: 'http://10.0.2.2:5173', // uncomment for Android emulator live reload
    // cleartext: true,
  },
  plugins: {
    SplashScreen: {
      launchShowDuration: 1500,
      backgroundColor: '#0a0a0a',
    },
    StatusBar: {
      style: 'DARK',
      backgroundColor: '#0a0a0a',
    },
    PushNotifications: {
      presentationOptions: ['badge', 'sound', 'alert'],
    },
  },
  // Android: use modern edge-to-edge, iOS: respect safe area via CSS env()
  android: {
    backgroundColor: '#0a0a0a',
  },
  ios: {
    contentInset: 'always',
    backgroundColor: '#0a0a0a',
  },
};

export default config;
