# Spain Legal

A Scroll Builder plugin. Questions about Spanish law, answered from the current text in the official gazette (BOE),
with the act and article.

1. Type your question and press “Prepare the question”.
2. Read the message and send it yourself, in a chat with a project.
3. Claude finds the act, reads the wording in force and leaves the answer in the plugin, with the date it looked.

Or just ask in a chat with a project (“how long can a probation period last in Spain?”): the `consultar-boe` skill does
the same.

The plugin does not go online: Claude is the one who queries the BOE open API, sending only words from the title of the
act.

**Guidance from the BOE text. It is not a substitute for a lawyer.** It does not cover case law or collective
agreements, and many regional and municipal rules are left out. The BOE texts are in Spanish.
