import "./globals.css";

export const metadata = {
  title: "BeRAM · Road Damage Monitor",
  description:
    "Live AI-powered pothole and road crack detection dashboard with GPS reporting, severity classification and privacy-safe image annotations.",
  applicationName: "BeRAM",
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "BeRAM",
  },
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f2f2f7" },
    { media: "(prefers-color-scheme: dark)", color: "#020617" },
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
