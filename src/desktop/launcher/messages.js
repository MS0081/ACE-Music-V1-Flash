// What the native side and the setup it runs report in English, with the setup page's key for
// each. {name} marks a variable part. The texts are those of launch.rs, main.rs and the shared
// runtime.rs; src/tests/web/locales.test.cjs checks that they are still there.
const NATIVE_MESSAGES = [
  ['Connected to the running service; reusing its models.', 'status.reusing'],
  ['Starting the resident service…', 'status.starting_service'],
  ['Stopping the running service to apply the new setup…', 'status.restarting'],
  ['Using uv: {path}', 'status.uv_found'],
  ['Installing uv for ACE Music (shell configuration stays unchanged)…', 'status.uv_install'],
  ['Waiting for the other environment setup to finish…', 'status.setup_wait'],
  ['Python environment is ready; reusing installed dependencies.', 'status.env_reused'],
  ['Existing Python environment verified; restored its ready marker without reinstalling.', 'status.env_restored'],
  ['Preparing Python {version} and the inference dependencies…', 'status.env_preparing'],
  ['Python environment verified.', 'status.env_verified'],
  ['Environment ready. Models will load when the service starts.', 'status.env_ready'],
  ['The selected port is occupied by an unrecognized service', 'error.port_taken'],
  ['Could not check the local music service', 'error.probe'],
  ['Missing bundled acemusic program. Build the CLI before the desktop client.', 'error.no_cli'],
  ['Service start finished but no service is reachable', 'error.unreachable'],
  ['No folder at {path}', 'error.no_folder'],
  ['Service is not ready', 'error.not_ready'],
  ['This action is only available from the bundled setup page', 'error.setup_page'],
  ['Could not start the requested program', 'error.spawn'],
  ['Command failed ({status}). See the output above; retry after fixing the reported error.', 'error.command'],
  ['ACEMUSIC_UV must point to uv {version} or newer', 'error.uv_version'],
  ['Could not download the official uv installer', 'error.uv_download'],
  ['uv installation did not produce a usable executable', 'error.uv_install'],
  ['M1-Music supports macOS on Apple Silicon only', 'error.platform'],
  ['Python environment verification failed: {detail}', 'error.verify'],
];

// The message in the page's language when it is one of the above; a cause the native side
// appended after ": " is translated the same way, and anything unknown is kept as it came.
function nativeText(message, t) {
  for (const [pattern, key] of NATIVE_MESSAGES) {
    const names = [];
    const source = pattern.replace(/\{(\w+)\}|[.*+?^$()|[\]\\]/g, (match, name) => {
      if (!name) return '\\' + match;
      names.push(name);
      return '(.+?)';
    });
    const match = new RegExp('^' + source + '$', 's').exec(message);
    if (match) {
      return t(key, Object.fromEntries(names.map((name, index) => [name, nativeText(match[index + 1], t)])));
    }
  }
  const split = message.indexOf(': ');
  if (split > 0) {
    const head = message.slice(0, split);
    const entry = NATIVE_MESSAGES.find(([pattern]) => pattern === head);
    if (entry) return t('error.cause', { message: t(entry[1]), cause: nativeText(message.slice(split + 2), t) });
  }
  return message;
}
