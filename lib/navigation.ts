import {
  BookOpen,
  Bot,
  BrainCircuit,
  Camera,
  CircleHelp,
  Clapperboard,
  Database,
  LayoutDashboard,
  Network,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Watch,
  type LucideIcon,
} from "lucide-react";

export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  description: string;
};

export const NAV_ITEMS: NavItem[] = [
  {
    label: "Dashboard",
    href: "/dashboard",
    icon: LayoutDashboard,
    description:
      "Fleet overview, robot status, and system health at a glance.",
  },
  {
    label: "Device Setup",
    href: "/device-setup",
    icon: Settings,
    description:
      "Discover and verify KER, follower, CAN-FD, cameras, and controller readiness.",
  },
  {
    label: "Control Robot",
    href: "/control-robot",
    icon: Bot,
    description:
      "Switch between MuJoCo simulation and measured physical OpenArm telemetry.",
  },
  {
    label: "LeRobot Record",
    href: "/lerobot-record",
    icon: Database,
    description:
      "Preview cameras and record synchronized LeRobot-compatible demonstrations.",
  },
  {
    label: "Recordings",
    href: "/recordings",
    icon: Clapperboard,
    description:
      "Browse recorded datasets and watch episode videos from local storage.",
  },
];

export const ADVANCED_NAV_ITEMS: NavItem[] = [
  {
    label: "Leader Devices",
    href: "/leader-devices",
    icon: Watch,
    description:
      "Monitor the KER leader arm and its connection state.",
  },
  {
    label: "Browse Datasets",
    href: "/datasets",
    icon: Database,
    description:
      "Explore, manage, and export recorded robotics datasets and episodes.",
  },
  {
    label: "Calibration",
    href: "/calibration",
    icon: SlidersHorizontal,
    description:
      "Calibrate joints, cameras, and sensors to keep robots accurate.",
  },
  {
    label: "AI Training",
    href: "/ai-training",
    icon: BrainCircuit,
    description:
      "Launch and monitor training runs on your robotics datasets.",
  },
  {
    label: "AI Control",
    href: "/ai-control",
    icon: Sparkles,
    description:
      "Deploy trained policies and let AI drive robot behavior.",
  },
  {
    label: "Admin Configuration",
    href: "/admin-configuration",
    icon: Settings,
    description:
      "Platform settings, users, permissions, and environment configuration.",
  },
  {
    label: "API Documentation",
    href: "/api-documentation",
    icon: BookOpen,
    description:
      "Reference documentation for the Mirality API and integrations.",
  },
  {
    label: "Camera Overview",
    href: "/camera-overview",
    icon: Camera,
    description:
      "Live feeds and management for robot-mounted and workspace cameras.",
  },
  {
    label: "Network Management",
    href: "/network-management",
    icon: Network,
    description:
      "Configure network interfaces, connectivity, and robot discovery.",
  },
  {
    label: "Guide",
    href: "/guide",
    icon: CircleHelp,
    description:
      "Operator manual, workflow instructions, safety notes, and troubleshooting.",
  },
];

export const ALL_NAV_ITEMS = [...NAV_ITEMS, ...ADVANCED_NAV_ITEMS];
export const DEFAULT_ROUTE = "/dashboard";

export function getNavItem(href: string): NavItem | undefined {
  return ALL_NAV_ITEMS.find((item) => item.href === href);
}
