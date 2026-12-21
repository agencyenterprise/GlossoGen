import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // agentRules and agentUpgrade each make `next dev` write a block into an
  // AGENTS.md here. CLAUDE.md carries the advice instead.
  agentRules: false,
  experimental: {
    agentUpgrade: false,
  },
};

export default nextConfig;
