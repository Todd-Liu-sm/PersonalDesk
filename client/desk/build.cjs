const fs = require('node:fs')
const esbuild = require('esbuild')
const path = require('node:path')
async function build() {
  const vite = await import('vite'),
    vue = (await import('@vitejs/plugin-vue')).default
  await vite.build({
    root: __dirname,
    base: './',
    configFile: false,
    plugins: [vue()],
    build: { outDir: 'dist', emptyOutDir: true, reportCompressedSize: false },
  })
  const main = esbuild.buildSync({
    metafile: true,
    entryPoints: ['main.cjs'],
    platform: 'node',
    bundle: true,
    external: ['electron'],
    outfile: 'dist/main.cjs',
  })
  fs.copyFileSync('../public/desk.png','dist/icon.png')
  fs.copyFileSync('preload.cjs', 'dist/preload.cjs')
  fs.copyFileSync('observe.cjs', 'dist/observe.cjs')
  for (const file of ['phone.html', 'phone.js']) fs.copyFileSync(file, 'dist/' + file)
  const mcp = esbuild.buildSync({
    entryPoints: ['mcp.ts'],
    platform: 'node',
    bundle: true,
    metafile: true,
    outfile: 'dist/desk-mcp.cjs',
  })
  fs.writeFileSync(
    'dist/package.json',
    JSON.stringify({ name: 'personal-desk', version: require('./package.json').version, main: 'main.cjs' }),
  )
  let licenses = ['vendor/codeg/LICENSE', '../../LICENSE','vendor/workbench/LICENSE', 'vendor/workbench/THIRD_PARTY_NOTICES.md']
  for (const id of [
    'vue',
    '@lucide/vue',
    '@fullcalendar/core',
    '@fullcalendar/daygrid',
    '@fullcalendar/interaction',
    'preact',
  ]) {
    const root = path.dirname(require.resolve(id + '/package.json'))
    const file = fs.readdirSync(root).find((x) => /^license/i.test(x))
    licenses.push(path.join(root, file))
  }
  const packages = new Set(
    Object.keys({ ...mcp.metafile.inputs, ...main.metafile.inputs })
      .map((p) => p.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//)?.[1])
      .filter(Boolean),
  )
  for (const dir of packages) {
    const file = fs.readdirSync(dir).find((x) => /^license(\.|$)/i.test(x))
    if (file) licenses.push(path.join(dir, file))
    else console.warn('请检查许可证', dir)
  }
  fs.writeFileSync(
    'dist/NOTICES.txt',
    licenses.map((p) => path.basename(path.dirname(p)) + '\n' + fs.readFileSync(p, 'utf8')).join('\n\n'),
  )
}
build().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
