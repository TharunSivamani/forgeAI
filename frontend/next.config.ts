import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The dev-mode "N" badge sits over the sidebar footer and animates while the page works.
  // Build errors still show in the overlay. Remove this line to bring the badge back.
  devIndicators: false,
};

export default nextConfig;
