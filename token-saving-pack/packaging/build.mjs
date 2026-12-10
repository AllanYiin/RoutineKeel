import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const shell = join(root, "crates", "setup-shell");
const cli = join(root, "node_modules", "@tauri-apps", "cli", "tauri.js");
const targets = JSON.parse(readFileSync(join(root, "packaging", "targets.json"), "utf8"));
const platform = {win32:"windows", darwin:"macos", linux:"linux"}[process.platform];
if (!platform) throw new Error("This platform does not have a release target.");
if (platform !== "macos" && process.arch !== "x64") {
  throw new Error("The current release matrix expects an x64 build machine on Windows or Linux.");
}
const { bundles: [bundle], targets: [target] } = targets[platform];
const ext = {nsis:"-setup.exe", dmg:".dmg", deb:".deb"}[bundle];

function run(executable, args, { cwd = root, capture = false, env = process.env } = {}) {
  const result = spawnSync(executable, args, { cwd, env, encoding: "utf8", windowsHide: true,
    stdio: capture ? ["ignore", "pipe", "inherit"] : "inherit" });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${basename(executable)} exited with status ${result.status}`);
  return result.stdout;
}

function signingReport(artifact) {
  if (platform === "windows") {
    const bytes = readFileSync(artifact);
    const pe = bytes.readUInt32LE(0x3c);
    if (bytes.readUInt16LE(0) !== 0x5a4d || bytes.readUInt32LE(pe) !== 0x4550) {
      throw new Error("The Windows installer is not a PE executable.");
    }
    const optional = pe + 24;
    const magic = bytes.readUInt16LE(optional);
    if (magic !== 0x10b && magic !== 0x20b) throw new Error("Unsupported PE optional header.");
    const certificate = optional + (magic === 0x20b ? 112 : 96) + 4 * 8;
    if (bytes.readUInt32LE(certificate) === 0 && bytes.readUInt32LE(certificate + 4) === 0) {
      return { authenticode: "NotSigned" };
    }
    const status = run("pwsh.exe", ["-NoProfile", "-NonInteractive", "-Command",
      "(Get-AuthenticodeSignature -LiteralPath $env:TSP_SIGNATURE_ARTIFACT).Status.ToString()"], {
      capture: true, env: { ...process.env, TSP_SIGNATURE_ARTIFACT: artifact },
    }).trim();
    return { authenticode: status };
  }
  if (platform === "macos") {
    run("hdiutil", ["verify", artifact]);
    const stapled = spawnSync("xcrun", ["stapler", "validate", artifact], { cwd: root, windowsHide: true, stdio: "ignore" });
    return { diskImageVerified: true, notarizationTicketVerified: stapled.status === 0 };
  }
  run("dpkg-deb", ["--info", artifact]);
  const listing = run("dpkg-deb", ["--contents", artifact], { capture: true });
  if (!listing.includes("runtime/tsp")) throw new Error("Debian package is missing the bundled Pack runtime");
  return { archiveVerified: true, runtimeIncluded: true };
}

const metadata = JSON.parse(run("cargo", ["metadata", "--manifest-path", join(root, "Cargo.toml"),
  "--locked", "--no-deps", "--format-version", "1"], { capture: true }));
const targetDirectory = metadata.target_directory;
const work = join(root, ".dev-cache", "bundle", platform);
mkdirSync(work, { recursive: true });
const runtimeName = platform === "windows" ? "tsp.exe" : "tsp";
const runtime = join(work, runtimeName);
if (!process.argv.includes("--verify-only")) {
  const runtimeTargets = platform === "macos" ? ["aarch64-apple-darwin", "x86_64-apple-darwin"] : [target];
  for (const nativeTarget of runtimeTargets) {
    run("cargo", ["build", "--locked", "-p", "pack-core", "--bin", "tsp", "--release", "--target", nativeTarget]);
  }
  const built = runtimeTargets.map(nativeTarget => join(targetDirectory, nativeTarget, "release", runtimeName));
  if (platform === "macos") {
    run("lipo", ["-create", ...built, "-output", runtime]);
  } else {
    copyFileSync(built[0], runtime);
  }
  const artifactConfig = {
    bundle: {
      useLocalToolsDir: true,
      resources: { [runtime.replaceAll("\\", "/")]: `runtime/${runtimeName}` },
    },
  };
  if (platform === "windows" && process.env.TSP_WINDOWS_CERTIFICATE_THUMBPRINT) {
    artifactConfig.bundle.windows = {
      certificateThumbprint: process.env.TSP_WINDOWS_CERTIFICATE_THUMBPRINT,
      digestAlgorithm: "sha256",
    };
  }
  const configuration = join(work, "tauri.bundle.json");
  writeFileSync(configuration, JSON.stringify(artifactConfig, null, 2) + "\n");
  run(process.execPath, [cli, "build", "--ci", "--target", target, "--bundles", bundle, "--config", configuration], { cwd: shell });
}

const bundleDirectory = join(targetDirectory, target, "release", "bundle", bundle);
const buildArtifacts = readdirSync(bundleDirectory).filter(file => file.endsWith(ext));
const version = JSON.parse(readFileSync(join(shell, "tauri.conf.json"), "utf8")).version;
const matching = buildArtifacts.filter(file => file.includes(`_${version}_`));
if (matching.length !== 1) throw new Error(`Expected one ${bundle} package at version ${version}; found ${matching.length}.`);
const output = join(root, "artifacts", platform);
const original = join(bundleDirectory, matching[0]);
const artifact = join(output, matching[0]);
const bytes = readFileSync(original);
const manifest = {
  version, platform, target, artifact: basename(artifact), size: bytes.length,
  sha256: createHash("sha256").update(bytes).digest("hex"),
  validation: signingReport(original),
};
if (process.env.TSP_REQUIRE_SIGNING === "1") {
  if (platform === "windows" && manifest.validation.authenticode !== "Valid") {
    throw new Error("The candidate is missing a valid Windows signature.");
  }
  if (platform === "macos" && !manifest.validation.notarizationTicketVerified) {
    throw new Error("The candidate is missing a verified macOS notarization ticket.");
  }
}
mkdirSync(output, { recursive: true });
copyFileSync(original, artifact);
writeFileSync(join(output, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
console.log(JSON.stringify(manifest, null, 2));
