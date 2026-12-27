// Exercise the real Brave CLI parser and GN argument generator without Chromium.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const load = name => import(pathToFileURL(resolve('build/commands/lib', name)))
const { program } = await load('program.ts')
const options = await load('buildOptions.ts')
const { default: config } = await load('config.ts')
const { getBuildArgs } = await load('buildArgs.ts')
const spec = JSON.parse(readFileSync(new URL('../config.json', import.meta.url)))
const pkg = JSON.parse(readFileSync('package.json'))
const backend = process.env.ANDROID_SYNC_BACKEND ?? spec.sync
spec.package += { google: '', 'google-play': '.play', brave: '.chain' }[backend]
process.env.BRAVE_SERVICES_KEY = 'fixture-service'
if (backend !== 'brave') process.env.GOOGLE_API_KEY = 'fixture-key'
if (backend === 'google') {
  process.env.GOOGLE_DEFAULT_CLIENT_ID = 'fixture.apps.googleusercontent.com'
  process.env.GOOGLE_DEFAULT_CLIENT_SECRET = 'fixture-secret'
}

await program
  .apply(options.supportBuildConfigArg)
  .apply(options.supportBuildDir)
  .apply(options.supportTargetConfig)
  .apply(options.supportGnArgs)
  .apply(options.supportGnGenOptions)
  .apply(options.supportNinjaOptions)
  .action((mode, opts) => {
    config.buildConfig = mode
    config.update(opts)
    const args = getBuildArgs(config)
    assert.equal(config.braveVersion, pkg.version)
    assert.equal(config.gitCachePath, undefined)
    assert.equal(config.chromiumCustomVars.checkout_pgo_profiles, false)
    assert.equal(config.chromiumCustomVars.checkout_clangd, false)
    assert.equal(config.chromiumCustomVars.checkout_clang_coverage_tools, false)
    assert.equal(config.channel, 'development')
    assert.equal(config.outputDir, resolve('../out/AndroidSync'))
    assert.deepEqual(config.buildTargets, ['brave'])
    assert.equal(args.target_os, 'android')
    assert.equal(args.target_cpu, 'arm64')
    assert.equal(args.target_android_output_format, 'apk')
    assert.equal(args.chrome_public_manifest_package, spec.package)
    assert.equal(args.brave_services_key, 'fixture-service')
    if (backend !== 'brave') {
      assert.equal(args.google_api_key, 'fixture-key')
      assert.equal(args.google_default_client_id, process.env.GOOGLE_DEFAULT_CLIENT_ID)
      assert.equal(args.google_default_client_secret, process.env.GOOGLE_DEFAULT_CLIENT_SECRET)
    }
    assert.equal(args.is_official_build, true)
    assert.equal(args.require_brave_service_keys, false)
    assert.equal(args.chrome_pgo_phase, 2)
    assert.equal(args.skip_signing, true)
    assert.equal(args.is_component_build, false)
    assert.equal(args.is_debug, false)
    assert.equal(args.enable_android_secondary_abi, false)
    assert.equal(args.use_remoteexec, false)
    assert.equal(args['import("//brave/infra/config/generated/defaults/android_defaults.gni")'], null)
    assert.match(readFileSync('infra/config/generated/defaults/android_defaults.gni', 'utf8'),
      /^enable_extensions_core = true$/m)
    // The icon set of this channel, which also names the app.
    const icons = readFileSync('build/commands/lib/branding.js', 'utf8')
      .match(/channel === 'development'\) \{[^}]*androidIconSet = '(\w+)'/)[1]
    assert.equal(icons, 'res_brave')
    assert.ok(readFileSync(`app/theme/brave/android/${icons}_base/values/channel_constants.xml`,
      'utf8').includes(`>${spec.label}</string>`))
    console.log(`Brave ${pkg.version} build configuration OK: ${spec.package} (arm64 APK)`)
  })
  .parseAsync()
