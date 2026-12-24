import {
  FloatingArrow,
  FloatingPortal,
  arrow,
  autoUpdate,
  flip,
  offset,
  shift,
  useDismiss,
  useFloating,
  useFocus,
  useHover,
  useInteractions,
  useMergeRefs,
  useRole,
  useTransitionStyles,
  type Placement,
} from "@floating-ui/react";
import {
  cloneElement,
  isValidElement,
  useRef,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";

export interface GlassTooltipProps {
  content: ReactNode;
  shortcut?: string;
  placement?: Placement;
  delayOpen?: number;
  disabled?: boolean;
  children: ReactElement<Record<string, unknown>>;
}

export function GlassTooltip({
  content,
  shortcut,
  placement = "top",
  delayOpen = 150,
  disabled = false,
  children,
}: GlassTooltipProps) {
  const [open, setOpen] = useState(false);
  const arrowRef = useRef<SVGSVGElement | null>(null);

  const hasContent =
    !disabled &&
    content !== null &&
    content !== undefined &&
    content !== false &&
    content !== "";

  const { refs, floatingStyles, context } = useFloating({
    open: hasContent && open,
    onOpenChange: setOpen,
    placement,
    whileElementsMounted: autoUpdate,
    middleware: [
      offset(9),
      flip({ padding: 10, fallbackAxisSideDirection: "start" }),
      shift({ padding: 10 }),
      arrow({ element: arrowRef, padding: 8 }),
    ],
  });

  const hover = useHover(context, {
    enabled: hasContent,
    move: false,
    delay: { open: delayOpen, close: 60 },
  });
  const focus = useFocus(context, { enabled: hasContent });
  const dismiss = useDismiss(context, { enabled: hasContent });
  const role = useRole(context, { role: "tooltip" });

  const { getReferenceProps, getFloatingProps } = useInteractions([
    hover,
    focus,
    dismiss,
    role,
  ]);

  const { isMounted, styles: transitionStyles } = useTransitionStyles(context, {
    duration: { open: 150, close: 100 },
    initial: ({ side }) => ({
      opacity: 0,
      transform:
        side === "top"
          ? "translateY(4px) scale(0.96)"
          : side === "bottom"
          ? "translateY(-4px) scale(0.96)"
          : side === "left"
          ? "translateX(4px) scale(0.96)"
          : "translateX(-4px) scale(0.96)",
    }),
    open: {
      opacity: 1,
      transform: "translate(0px, 0px) scale(1)",
    },
    close: {
      opacity: 0,
      transform: "scale(0.97)",
    },
  });

  const childRef = isValidElement(children)
    ? (children.props as { ref?: React.Ref<unknown> }).ref
    : undefined;
  const mergedRef = useMergeRefs([refs.setReference, childRef ?? null]);

  if (!hasContent || !isValidElement(children)) {
    return children;
  }

  const isChildDisabled = Boolean(children.props.disabled);

  const triggerNode = isChildDisabled ? (
    <span
      ref={refs.setReference}
      className="glass-tooltip-disabled-wrap"
      tabIndex={0}
      {...getReferenceProps()}
    >
      {children}
    </span>
  ) : (
    cloneElement(
      children,
      {
        ...getReferenceProps(children.props),
        ref: mergedRef,
      }
    )
  );

  return (
    <>
      {triggerNode}
      {isMounted ? (
        <FloatingPortal>
          <div
            ref={refs.setFloating}
            style={floatingStyles}
            className="glass-tooltip-positioner"
            {...getFloatingProps()}
          >
            <div style={transitionStyles} className="glass-tooltip">
              <span className="glass-tooltip-inner">
                <span>{content}</span>
                {shortcut ? <kbd className="glass-tooltip-kbd">{shortcut}</kbd> : null}
              </span>
              <FloatingArrow
                ref={arrowRef}
                context={context}
                className="glass-tooltip-arrow"
                width={10}
                height={5}
                tipRadius={1.5}
              />
            </div>
          </div>
        </FloatingPortal>
      ) : null}
    </>
  );
}
