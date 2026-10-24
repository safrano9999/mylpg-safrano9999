// Source of truth: SCRIPTS/githubactions. Generated copies are overwritten.
// GitHub runner only; no external network requests.
import assert from 'node:assert/strict';
const sdk = '/usr/local/lib/node_modules/supergateway/node_modules/@modelcontextprotocol/sdk/dist/esm';
const { Client } = await import(`${sdk}/client/index.js`);
const { StreamableHTTPClientTransport } = await import(`${sdk}/client/streamableHttp.js`);
const expected = ['distance_air_km', 'distance_road_km', 'find_lpg_nearby', 'get_data_status',
  'get_lpg_station', 'rank_lpg_by_road_distance', 'refresh_lpg_data'].sort();
for (let i = 0; i < 2; i++) {
  const client = new Client({name:'mylpg-smoke',version:'1'});
  const transport = new StreamableHTTPClientTransport(new URL('http://127.0.0.1:8000/mcp'));
  try {
    await client.connect(transport);
    assert(transport.sessionId);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(t=>t.name).sort(), expected);
    assert.equal(tools.find(t=>t.name==='refresh_lpg_data').annotations.readOnlyHint, false);
    const result = await client.callTool({name:'distance_air_km',arguments:{from_lat:49.4,from_lon:8.7,to_lat:49.4,to_lon:8.7}});
    assert(!result.isError);
    const data = result.structuredContent || JSON.parse(result.content.find(c=>c.type==='text').text);
    assert.equal(data.distance_air_km,0);
    await transport.terminateSession();
  } finally { await client.close(); }
}
console.log('myLPG HTTP sessions, seven tool schemas and deterministic distance passed.');
