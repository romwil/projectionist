import type { ComponentProps } from "react";
import ShellTopbar from "./ShellTopbar";
import HouseholdBanner from "./HouseholdBanner";
import OwnerCodeBanner from "./ownerCode/OwnerCodeBanner";

/**
 * The top bar (design/specs/app-shell.md), with the household message banner
 * (design/specs/system.md §3) sitting underneath. Finish setting up lives on
 * Admin Home.
 */
export default function PrimaryTopbar(props: ComponentProps<typeof ShellTopbar>) {
  const signedIn = props.authReady !== false;
  return (
    <>
      <ShellTopbar {...props} />
      <OwnerCodeBanner isOwner={signedIn && Boolean(props.isOwner)} />
      <HouseholdBanner enabled={signedIn} />
    </>
  );
}
