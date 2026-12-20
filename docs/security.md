# Security

## Folders the tools may use

MaxFCAgent's tools read and write files only inside these folders:

- the folder of the active FreeCAD document, once it is saved;
- the chat session folder;
- the folders you list in **Edit > Preferences > MaxFCAgent** (**Add…** picks a folder, **Remove** takes it off the list).

Any other path is refused with an error naming the allowed folders, and nothing is read or written. This holds for every tool that takes a file path: exports and imports, `document.save`, CAM templates, posts and reports, probe and G-code files, fonts and hatch patterns, file properties set with `object.set`, and file properties bound with `expression.set`, which take only a string literal `<<absolute path>>` (any other expression could compute a path elsewhere). `document.save` without a path saves the document in place only when its file is in an allowed folder, and `techdraw.page` takes only the template sizes FreeCAD ships. A path must be absolute (no relative path, no `~`), and neither `..` nor a symbolic link leads out of an allowed folder. FreeCAD's own fonts and hatch patterns, which `draft.fonts` and `draft.hatch` offer, stay readable.

An agent outside FreeCAD (the MCP server, also with `--headless`) has no chat session folder and starts with an unsaved document: add the project folder in the preferences of the FreeCAD it drives. The preference is the string `AllowedFolders` in `User parameter:BaseApp/Preferences/Mod/MaxFCAgent`, folders separated by `:` (`;` on Windows), so a folder whose path holds that character cannot be listed.
