# New release

## What's changed
- Added "ä ü ß" to improve German speech
- Added handlind for regional number separator differences
- Added Russian (Russia) language
- Added Dutch (Netherlands) language
- Added Slovak (Slovakia) language
- Added new configuration option `ask_for_further_commands` to control Alexa's behavior for asking further commands.
- Start a conversation with prompt from Home Assistant (thanks to [t07que])
- Fixed Issue #16
- Added Spanish (Mexico) language
- Added ASK feature support
- Added option to disable greeting question
- Fixed issue #29 (with boolean configurations)
- Fixed issue with keyword "no" inside a query/question
- Add SSML support and README example intent (HelpIntent) #30 (thanks to [dezihh])
- Added immediate confirmation response before forwarding request to LLM #31 (thanks to [dezihh])
- Add random phrase selection for all locale messages #35 (thanks to [rwunsch])
- Security hardening: locale files limited to the known strings, strict `debug` flag without long-lived token fallback, filtered SSML and escaped speech in any language, no remote images on the launch screen, HTTPS-only Home Assistant URL, hash-pinned dependencies, attested releases (see [doc/en/HARDENING.md](doc/en/HARDENING.md))

---

# Nova versão

## O que mudou
- Adicionado "ä ü ß" para melhorar a pronúncia do alemão
- Melhoria na manipulação de separadores de números de acordo região do idioma
- Adicionado o idioma Russo (Rússia)
- Adicionado o idioma Holandês (Holanda)
- Adicionado o idioma Eslovaco (Eslováquia)
- Adicionada nova opção de configuração `ask_for_further_commands` para controlar o comportamento da Alexa ao perguntar por mais comandos.
- Adicionado opção para iniciar uma conversa com Alexa a partir de um prompt do Home Assistant
- Corrigido o Issue #16
- Adicionado o idioma espanhol (México)
- Adicionado suporte à funcionalidade de perguntar à skill
- Adicionado opção para desabilitar a saudação inicial
- Corrigido erro #29 com configurações boleanas
- Corrigido erro com a palavra chave "não" dentro de um comando/pergunta
- Adicionado suporte a SSML com exemplo no README (HelpIntent) #30
- Adicionado resposta de confirmação imediata antes de enviar para LLM #31
- Adicionada seleção aleatória de frases para todas as mensagens de idioma #35 (thanks to [rwunsch])
- Hardening de segurança: arquivos de idioma limitados às strings conhecidas, opção `debug` estrita e sem uso de token de longa duração, SSML filtrado e fala escapada em qualquer idioma, nenhuma imagem remota na tela inicial, URL do Home Assistant somente em HTTPS, dependências fixadas por hash, releases com atestação (veja [doc/en/HARDENING.md](doc/en/HARDENING.md))
