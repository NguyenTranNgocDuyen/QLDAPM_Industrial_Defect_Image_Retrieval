// Offline import from a reviewed PostgreSQL backup. Unassigned records never enter the live API.
const { Client } = require('pg');
const { readFileSync } = require('node:fs');
const { uuid } = require('./dist/common');
function convert(row, kind) {
  const result = JSON.parse(row.analysis_json);
  const phone = kind === 'phone';
  const url = result.sourceImage.url;
  const parts = url.split('/');
  const id = uuid(parts[3]);
  const base = phone
    ? '/api/damage-assets/' + id + '/'
    : '/api/keyboard-inspections/' + id + '/assets/';
  if (
    url !== base + 'source.png' ||
    !result.assets ||
    !result.displayImage.url ||
    (phone
      ? !result.damage || !result.severity || result.scanId !== row.id
      : id !== row.id || result.inspectionId !== id)
  )
    throw Error('Unsupported historical record');
  for (const path of [
    result.displayImage.url,
    ...Object.values(result.assets),
  ]) {
    if (
      path != null &&
      (!path.startsWith(base) ||
        !/^[a-z_]+\.png$/.test(path.slice(base.length)))
    )
      throw Error('Invalid historical asset');
  }
  if (phone) {
    result.scanId = id;
    delete result.damage.error;
  }
  return { id, result };
}
async function migrate(source, stores, target, mappings, apply) {
  if (!Array.isArray(mappings))
    throw Error('Expected an array of attributions');
  const totals = await source.query(
    'select (select count(*)::int from scans) phone,(select count(*)::int from keyboard_inspections) keyboard',
  );
  const stats = {
    ...totals.rows[0],
    mapped: mappings.length,
    inserted: 0,
    unchanged: 0,
    apply,
  };
  await target.query('begin');
  try {
    await target.query(
      'create table if not exists legacy_links(kind text, source_id uuid, inspection uuid unique references inspections(id),primary key(kind,source_id))',
    );
    const seen = new Set();
    for (const map of mappings) {
      const { kind } = map;
      if (!['phone', 'keyboard'].includes(kind) || seen.has(kind + map.id))
        throw Error('Invalid mapping');
      seen.add(kind + map.id);
      const member = (
        await stores.query(
          'select * from members where store=$1 and account=$2',
          [uuid(map.store), uuid(map.account)],
        )
      ).rows[0];
      if (!member) throw Error('Unknown membership');
      const row = (
        await source.query(
          'select * from ' +
            (kind === 'phone' ? 'scans' : 'keyboard_inspections') +
            ' where id=$1',
          [uuid(map.id)],
        )
      ).rows[0];
      if (!row) throw Error('Missing legacy row');
      const { id, result } = convert(row, kind);
      const link = (
        await target.query(
          'select i.* from legacy_links l join inspections i on i.id=l.inspection where l.kind=$1 and source_id=$2',
          [kind, map.id],
        )
      ).rows[0];
      if (link) {
        if (
          link.id !== id ||
          link.store !== member.store ||
          link.account !== member.account
        )
          throw Error('Conflicting attribution');
        stats.unchanged++;
        continue;
      }
      await target.query(
        'insert into inspections(id,store,account,author,kind,batch,surface,device,filename,result,created) values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)',
        [
          id,
          member.store,
          member.account,
          member.name,
          kind,
          row.session_id || id,
          result.damage?.observed_surface || null,
          row.device_info,
          row.original_filename,
          result,
          row.created_at,
        ],
      );
      await target.query('insert into legacy_links values($1,$2,$3)', [
        kind,
        map.id,
        id,
      ]);
      stats.inserted++;
    }
    await target.query(apply ? 'commit' : 'rollback');
    return stats;
  } catch (e) {
    await target.query('rollback');
    throw e;
  }
}
async function main() {
  process.loadEnvFile('.env');
  if (!process.env.LEGACY_DATABASE_URL || !process.argv[2])
    throw Error('Provide LEGACY_DATABASE_URL and mapping file');
  const local = (name, port) =>
    new Client({
      host: '127.0.0.1',
      database: name,
      user: name,
      password: process.env[name.toUpperCase() + '_PASSWORD'],
      port,
    });
  const source = new Client({
      connectionString: process.env.LEGACY_DATABASE_URL,
    }),
    stores = local('store', 15472),
    target = local('inspection', 15473);
  const clients = [source, stores, target];
  try {
    for (const client of clients) await client.connect();
    for (const c of [source, stores])
      await c.query('begin isolation level repeatable read read only');
    console.log(
      await migrate(
        source,
        stores,
        target,
        JSON.parse(readFileSync(process.argv[2], 'utf8')),
        process.argv[3] === '--apply',
      ),
    );
  } finally {
    await Promise.all(clients.map((c) => c.end()));
  }
}
module.exports = { migrate };
if (require.main === module)
  main().catch((e) => {
    console.error('Import cancelled', e.code || e.name);
    process.exitCode = 1;
  });
