import type { ComponentProps } from "react";
import ShellTopbar from "./ShellTopbar";
import HouseholdBanner from "./HouseholdBanner";
import SetupReminderBanner from "./SetupReminderBanner";
import OwnerCodeBanner from "./ownerCode/OwnerCodeBanner";

/**
 * The top bar (design/specs/app-shell.md), with the owner setup reminder and
 * household message banner (design/specs/system.md §3) sitting underneath.
 */
export default function PrimaryTopbar(props: ComponentProps<typeof ShellTopbar>) {
  const signedIn = props.authReady !== false;
  return (
    <>
      <ShellTopbar {...props} />
      <SetupReminderBanner enabled={signedIn} isOwner={Boolean(props.isOwner)} />
      <OwnerCodeBanner isOwner={signedIn && Boolean(props.isOwner)} />
      <HouseholdBanner enabled={signedIn} />
    </>
  );
}
