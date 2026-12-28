# Kareero Listing Preview for Safari on Mac

With the signed containing app installed, open it once, open Safari Settings → Extensions, and enable Kareero Listing Preview. On a public Lever job page or the Odoo example, open the Safari toolbar action and choose **Read this listing**. Grant temporary website access if Safari asks. The popup shows the source, original address and read time. For a Lever job it captures the title and does not capture the employer or description. Close it to return to the page.

If the extension is unavailable, keep the page open. Press **Command-L** followed by **Command-C** to copy its address. You may paste it into a local note of your choice. Copying an address does not place a listing in Kareero. [Safari shortcuts](https://support.apple.com/guide/safari/keyboard-and-other-shortcuts-cpsh003/mac)

## Save the listing in Kareero

On a Kareero desktop build with **Listings**, you can enter the posting yourself. This works independently of the Safari extension. Keep the original page open so you can check what you enter.

1. Copy the page address using **Command-L**, then **Command-C**. In Kareero open **Today → Listings → Add listing manually**.
2. Enter the **Listing title** from the page and paste the address into **Original posting URL**. Employer and excerpt are optional. Leave the employer blank when the posting does not identify it.
3. Choose **Review listing** and compare the title, complete address and any excerpt against the page. Choose **Save listing** to store the reviewed text on this device. The saved item shows **Entered manually** and the time it was entered in Kareero.
4. Choose **Review later** to leave it unassigned. When ready, open **Today → Listings**, find it under **Unassigned listings** and choose **Choose a goal for …** on that item. Select the intended saved goal and activate **Link to selected goal**. From the save confirmation, **Choose a saved goal** also opens this selection.

After quitting and reopening Kareero, an unassigned item is in **Today → Listings**. After linking, open the chosen saved goal and expand **Manually entered listings** to find the original address, entry time and text. Safari’s **Read at** time belongs to its popup observation. The desktop entry records its own time and provenance.

## Build

A cross-platform staging command writes eleven files into a new directory, including the nine web runtime and artwork files, `LICENSE` and `SOURCE.json`. Their hashes appear on stdout. The staged directory is an input to the native build.

```sh
python3 tools/package_safari.py stage "/absolute/new/safari-resources"
python3 tools/package_safari.py archive "/absolute/new/safari-resources.zip"
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
```

On an Apple Silicon Mac with full Xcode and Apple's Safari web extension packager, run:

```sh
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
python3 tools/package_safari.py build "/absolute/new/safari-build"
```

The command creates a macOS-only Xcode project, builds the containing app with signing disabled, and checks its embedded extension IDs, exact web resources, extension point and native architectures. It does not open Xcode, Safari, the resulting app or a website. For a second inspection, pass the exact containing app path printed by the successful build to `python3 tools/package_safari.py inspect "/path/to/Kareero Listing Preview.app"`. Keep the source revision, Xcode version and both ARM64 bundle IDs with the unsigned build receipt. If a changed Apple template emits different IDs or resources, inspect that exact generated project before updating the contract.

For ordinary distribution, an authorized Apple release operator opens the generated project, configures the registered team and matching identities for both targets, then archives and distributes through the Mac App Store or through Developer ID signing plus notarization. Confirm the channel, accepted distribution state and real Safari enablement independently. Inspect the final signed bundle using the following command. It validates the signatures and matching team only. [Apple distribution](https://developer.apple.com/documentation/safariservices/distributing-your-safari-web-extension)

```sh
python3 tools/package_safari.py inspect --signed "/absolute/Kareero Listing Preview.app"
```
