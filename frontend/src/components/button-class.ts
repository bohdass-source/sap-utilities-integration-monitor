/** No client directive here: server components such as the 404 page need these classes too. */
export const motion = "transition-colors duration-200 ease-settle";
const buttonBase = `inline-flex items-center justify-center gap-2 rounded-md font-semibold whitespace-nowrap active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50 ${motion}`;
const buttonVariants = {
  primary: "bg-accent text-on-accent hover:bg-accent-strong",
  secondary: "border border-field bg-surface text-ink hover:bg-raised",
  quiet: "text-accent hover:bg-accent-soft",
};
const buttonSizes = { base: "px-3 py-2 text-sm", small: "px-2 py-1 text-xs" };

export type ButtonLook = { variant?: keyof typeof buttonVariants; size?: keyof typeof buttonSizes };

export const buttonClass = ({ variant = "secondary", size = "base" }: ButtonLook = {}): string =>
  `${buttonBase} ${buttonVariants[variant]} ${buttonSizes[size]}`;
