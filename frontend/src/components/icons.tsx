import {
  ArrowDownIcon,
  ArrowsClockwiseIcon,
  ArrowUpIcon,
  CheckCircleIcon,
  CircleHalfIcon,
  CircleIcon,
  ClockIcon,
  EyeIcon,
  type Icon,
  LockSimpleIcon,
  MinusIcon,
  PauseCircleIcon,
  ProhibitIcon,
  QuestionIcon,
  WarningIcon,
  XCircleIcon,
} from "@phosphor-icons/react";

import type { IconName } from "@/lib/labels";

export const icons: Record<IconName, Icon> = {
  check: CheckCircleIcon,
  x: XCircleIcon,
  warning: WarningIcon,
  clock: ClockIcon,
  repeat: ArrowsClockwiseIcon,
  question: QuestionIcon,
  circle: CircleIcon,
  progress: CircleHalfIcon,
  pause: PauseCircleIcon,
  prohibit: ProhibitIcon,
  up: ArrowUpIcon,
  down: ArrowDownIcon,
  minus: MinusIcon,
  lock: LockSimpleIcon,
  eye: EyeIcon,
};
