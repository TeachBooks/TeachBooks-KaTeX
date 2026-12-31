from copy import deepcopy
from pathlib import Path
from sphinx.application import Sphinx
from sphinx.util.fileutil import copy_asset_file
from sphinx.config import Config
from sphinx.errors import ExtensionError
from sphinxcontrib.katex import copy_file, write_katex_autorenderer_file, filename_autorenderer

import json5
import re

from sphinx.util import logging

logger = logging.getLogger(__name__)

DEFAULT_OPTIONS = {
    "trust": True,  # to enable commands starting with `html`
    "strict": False,  # to disable stopping on errors/warnings
    "globalGroup": True,  # to share macros defined in math within a page
    "throwOnError": False,  # to render math containing errors the same for non-prerendering and prerendering.
    "delimiters": [
        {"left": "$$", "right": "$$", "display": True},
        {"left": "\\(", "right": "\\)", "display": False},
        {"left": "\\begin{equation}", "right": "\\end{equation}", "display": True},
        {"left": "\\begin{align}", "right": "\\end{align}", "display": True},
        {"left": "\\begin{alignat}", "right": "\\end{alignat}", "display": True},
        {"left": "\\begin{gather}", "right": "\\end{gather}", "display": True},
        {"left": "\\begin{CD}", "right": "\\end{CD}", "display": True},
        {"left": "\\[", "right": "\\]", "display": True},
        {"left": "$", "right": "$", "display": False},
        {"left": "\\begin{align*}", "right": "\\end{align*}", "display": True},
        {"left": "\\begin{equation*}", "right": "\\end{equation*}", "display": True},
        {"left": "\\begin{alignat*}", "right": "\\end{alignat*}", "display": True},
        {"left": "\\begin{gather*}", "right": "\\end{gather*}", "display": True}
    ]
}

DEFAULT_MACROS = {
    "\\class": "\\htmlClass{#1}{#2}"  # port of MathJax `\class` to KaTeX `\htmlClass`
}

DEFAULT_SETTINGS = {"show_warnings": True}

def consume_unused_args(body, num_args):
    """Make KaTeX read all `num_args` arguments, also those `body` does not use.

    KaTeX counts the arguments of a string macro from the `#n` in its text.
    """
    used = body.replace("##", "")
    gobble = "".join(
        f"\\@firstoftwo{{}}{{#{n}}}"  # expands to nothing
        for n in range(1, num_args + 1)
        if f"#{n}" not in used
    )
    return gobble + body


def disable_patch(app: Sphinx, config: Config):
    # check whether jupyterbook_patches is loaded as an extension
    # if is is loaded, make sure the "mathjax" patch is disabled
    jupyterbook_patches = "jupyterbook_patches" in app.extensions
    if jupyterbook_patches:
        # get the config value, if present, ensuring a dict
        patch_config = config.patch_config
        if not isinstance(patch_config, dict):
            patch_config = dict()
        # get originally disabled patches
        if "disabled-patches" in patch_config:
            disabled_patches = patch_config["disabled-patches"]
        else:
            disabled_patches = []
        # add mathjax patch to disabled patches
        if "mathjax" not in disabled_patches:
            disabled_patches.append("mathjax")
            patch_config["disabled-patches"] = disabled_patches
            config.patch_config = patch_config

def port_and_set_config(app: Sphinx, config: Config):
    app.teachbooks_templates = []  # moved to app.env at builder-inited
    # Load settings for this extension
    settings = config.teachbooks_katex
    if not isinstance(settings, dict):
        raise ExtensionError(
            "[TeachBooks-KaTeX] `config.teachbooks_katex` must be a dictionary, "
            f"not a {type(settings).__name__}."
        )
    settings = DEFAULT_SETTINGS | settings
    # Raise an exception if unrecognised settings are found
    unknown_keys = set(settings) - set(DEFAULT_SETTINGS)
    if unknown_keys:
        raise ExtensionError(
            "[TeachBooks-KaTeX] The following keys in `config.teachbooks_katex` "
            f"are not supported: {', '.join(sorted(str(k) for k in unknown_keys))}"
        )
    if not isinstance(settings["show_warnings"], bool):
        raise ExtensionError(
            "[TeachBooks-KaTeX] The value of `config.teachbooks_katex.show_warnings` "
            f"must be a true boolean, not {settings['show_warnings']!r} "
            f"({type(settings['show_warnings']).__name__})"
        )
    # Add our custom CSS using the sphinxcontrib.katex interface,
    # without overriding a user value
    config.katex_custom_css = config.katex_custom_css or "teachbooks-katex-math.css"
    # Load user KaTeX settings
    katex_options = config.katex_options
    if isinstance(katex_options, str):
        if not katex_options.startswith("{"):
            katex_options = "{\n" + katex_options
        if not katex_options.endswith("}"):
            katex_options = katex_options + "\n}"
        katex_options = json5.loads(katex_options)
    # Add non-set options from default options without overriding user options
    katex_options = DEFAULT_OPTIONS | katex_options
    # add default macros without overriding user macros
    if "macros" in katex_options:
        katex_options["macros"] = DEFAULT_MACROS | katex_options["macros"]
    else:
        katex_options["macros"] = DEFAULT_MACROS
    # Port MathJax settings
    mathjax3_config = config.mathjax3_config
    mathjax3_original = deepcopy(mathjax3_config)
    if mathjax3_config:
        if "loader" in mathjax3_config:
            if "load" in mathjax3_config["loader"]:
                if "ui/lazy" in mathjax3_config["loader"]["load"]:
                    if settings["show_warnings"]:
                        logger.warning(
                            "[TeachBooks-KaTeX] KaTeX does not (yet) support "
                            "lazy-loading. "
                            "If you would like to have this option, "
                            "please raise an issue or open a pull request. "
                            "Alternatively, consider setting "
                            "`config.katex_prerender = true` "
                            "and install `node.js`."
                        )
                    mathjax3_original["loader"]["load"].remove("ui/lazy")
                # clean up "loader.load"
                if not mathjax3_original["loader"]["load"]:
                    mathjax3_original["loader"].pop("load", None)
            # clean up "loader"
            if not mathjax3_original["loader"]:
                mathjax3_original.pop("loader", None)
        if "chtml" in mathjax3_config:
            if "mtextInheritFont" in mathjax3_config["chtml"]:
                config.katex_inherit_font = True
                # register handling of "chtml.mtextInheritFont"
                mathjax3_original["chtml"].pop("mtextInheritFont", None)
            # clean up "chtml"
            if not mathjax3_original["chtml"]:
                mathjax3_original.pop("chtml", None)
        if "tex" in mathjax3_config:
            if "macros" in mathjax3_config["tex"]:
                for name, command in mathjax3_config["tex"]["macros"].items():
                    if not isinstance(name, str):
                        name = str(name)
                    name = "\\" + name
                    if isinstance(command, list):
                        if len(command) > 2:
                            if not isinstance(command[2], list):
                                # Command with optional argument
                                # So construct 3 new arguments to handle this
                                command_wo_opt_name = name + "WOOpt"
                                command_wo_opt = command[0].replace("#1",command[2])
                                for arg in range(2,command[1]+1):
                                    command_wo_opt = command_wo_opt.replace(f"#{arg}",f"#{arg-1}")
                                command_wo_opt = consume_unused_args(
                                    command_wo_opt, command[1] - 1
                                )
                                command_w_opt = command[0]
                                for arg in range(1,command[1]+1):
                                    command_w_opt = command_w_opt.replace(f"#{arg}",f"##{arg}")
                                head = f"\\def{name}Args[##1]"
                                for arg in range(2,command[1]+1):
                                    head += f"##{arg}"
                                command_w_opt = head+f"{{{command_w_opt}}}{name}Args#1"
                                command_w_opt_name = name + "WOpt"
                                command = f"\\@ifnextchar[{command_w_opt_name}{command_wo_opt_name}"
                                # katex defined macros take precedence
                                if name not in katex_options["macros"]:
                                    katex_options["macros"][str(name)] = command
                                    katex_options["macros"][str(command_w_opt_name)] = command_w_opt
                                    katex_options["macros"][str(command_wo_opt_name)] = command_wo_opt
                            else:
                                # Command with template strings
                                new_command = name
                                for i in range(command[1]):
                                    new_command += f"{{#{i + 1}}}"
                                full_command = name + (command[2][0] or "")
                                for i in range(command[1]):
                                    full_command += f"#{i + 1}"
                                    full_command += command[2][i + 1] or ""
                                command = consume_unused_args(command[0], command[1])
                                # katex defined macros take precedence
                                if name not in katex_options["macros"]:
                                    katex_options["macros"][str(name)] = command
                                    app.teachbooks_templates.append(
                                        (full_command, new_command)
                                    )
                        else:
                            # katex defined macros take precedence
                            if name not in katex_options["macros"]:
                                katex_options["macros"][str(name)] = consume_unused_args(
                                    command[0], command[1]
                                )
                    else: # regular no opt, no template command
                        # katex defined macros take precedence
                        if name not in katex_options["macros"]:
                            katex_options["macros"][str(name)] = command
                # register handling of "tex.macros"
                mathjax3_original["tex"].pop("macros", None)
            # clean up "tex"
            if not mathjax3_original["tex"]:
                mathjax3_original.pop("tex", None)
    config.katex_options = katex_options
    if settings["show_warnings"] and mathjax3_original:
        logger.warning(
            "[TeachBooks-KaTeX] The following options in `mathjax3_config` "
            "have not been processed:\n"
            f"{json5.dumps(mathjax3_original, indent=4)}"
            "\nIf you would like to have (some of) these options processed, "
            "please raise an issue or open a pull request."
        )

    return

def _fix_thebe_prerender_combo(app: Sphinx):
    
    # To support Thebe-generated math and trigger KaTeX,
    # KaTeX should also be added as js scripts and such when
    # katex_prerender is true.
    # sphinxcontrib-katex does not do this, so the next lines are 
    # based on that package
    
    if app.config.katex_prerender:
        old_js_add = getattr(app, 'add_javascript', None)
        add_js = getattr(app, 'add_js_file', old_js_add)
        # KaTeX JS
        add_js(app.config.katex_js_path)
        copy_file(app, app.config.katex_js_path)
        # KaTeX auto-renderer
        add_js(app.config.katex_autorender_path)
        copy_file(app, app.config.katex_autorender_path)
        # Automatic math rendering and custom CSS
        # https://github.com/KaTeX/KaTeX/blob/main/contrib/auto-render/README.md
        write_katex_autorenderer_file(app, filename_autorenderer)
        add_js(filename_autorenderer)

    return

def copy_custom_assets(app: Sphinx, exc: Exception | None) -> None:
    # Only copy when building HTML and if the build succeeded
    if app.builder.format == "html" and not exc:
        src = Path(__file__).parent / "_static" / "teachbooks-katex-math.css"
        dest = Path(app.builder.outdir) / "_static"
        copy_asset_file(str(src), str(dest))


def modify_css_attributes(
    app: Sphinx, pagename: str, templatename: str, context: dict, doctree
) -> None:
    """Add crossorigin attribute to KaTeX CSS in page context."""
    if "css_files" not in context:
        return

    for css_file in context["css_files"]:
        # Sphinx uses _CascadingStyleSheet objects with filename and attributes
        if hasattr(css_file, "filename") and hasattr(css_file, "attributes"):
            # Match KaTeX CSS by filename
            if str(css_file.filename) == str(app.config.katex_css_path):
                # The attributes dict is mutable, even though the object is immutable
                css_file.attributes["crossorigin"] = "anonymous"

def _convert_text_block(block):
    """Convert one \\text block so math sits outside text, closing and reopening enclosing groups."""
    stack = []  # openers of groups still open in the source, e.g. "\\text{" or "{"
    out = []
    in_math = False
    i = 0
    while i < len(block):
        if block.startswith("\\(", i) or block.startswith("\\)", i) or block[i] == "$":
            if in_math:
                out.append("".join(stack))
            else:
                out.append("}" * len(stack))
            in_math = not in_math
            i += 1 if block[i] == "$" else 2
            continue
        # Only match group openers when not in math mode
        group = re.match(r"\\text[A-Za-z]*\{|\{", block[i:])
        if group and not in_math:
            stack.append(group.group())
            out.append(group.group())
            i += len(group.group())
            continue
        if block[i] == "}" and not in_math:
            if stack:
                stack.pop()
            out.append("}")
            i += 1
            continue
        if block[i] == "\\":
            out.append(block[i : i + 2])
            i += 2
            continue
        out.append(block[i])
        i += 1
    return "".join(out)


def replace_text_in_source(app, docname, source):
    # Replace \text{... $...$ ...} with \text{... }...\text{ ...}

    # step 1: find all occurrences of \text in source[0]
    # (also matches \text-prefixed commands such as \textbf and \textit)
    text_occurrences = list(re.finditer(r"\\text[A-Za-z]*", source[0]))

    # step 2: for each of the occurrences find the first { after it.
    # then use { } pair bracket counting to find the matching closing }.
    # make a new list containing the exact string from source[0] starting
    # from the occurrence to the matching closing }.
    text_blocks = []
    for occurrence in text_occurrences:
        open_index = source[0].find("{", occurrence.end())
        if open_index == -1:
            continue
        depth = 0
        close_index = None
        i = open_index
        while i < len(source[0]):
            char = source[0][i]
            if char == "\\":
                # skip escaped characters such as \{ and \}
                i += 2
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    close_index = i
                    break
            i += 1
        if close_index is not None:
            text_blocks.append(source[0][occurrence.start() : close_index + 1])

    # step 3: remove every text_block from text_blocks so that remaining text blocks contain matching \( and \) and/or matching $ and $. 
    text_blocks = [
        block
        for block in text_blocks
        if (
            block.count("\\(") > 0
            and block.count("\\(") == block.count("\\)")
        )
        or (
            len(re.findall(r"(?<!\\)\$", block)) > 0
            and len(re.findall(r"(?<!\\)\$", block)) % 2 == 0
        )
    ]

    # Step 4: create a new list that replaces \( with } and replaces the matching \) with <command>{  , where <command> is the original \text command found.
    # Similarly replace an odd unescaped $ with } and an even unescaped $ with  <command>{
    # if this results in <command>{}, remove those

    replaced_blocks = []
    for block in text_blocks:
        command = re.match(r"\\text[A-Za-z]*", block).group()
        converted = _convert_text_block(block)
        while command + "{}" in converted:
            converted = converted.replace(command + "{}", "")
        replaced_blocks.append(converted)

    # step 5: perform the replacements 
    for original, replacement in zip(text_blocks, replaced_blocks):
        source[0] = source[0].replace(original, replacement, 1)


def setup(app: Sphinx):
    # Port MathJax and add KaTeX settings
    # Has to be before the builder-inited from sphinxcontrib.katex
    # Therefore connect with config-inited
    # Want to convert as many MathJax settings from other extensions
    # So very low priority
    app.connect("config-inited", port_and_set_config, priority=10000000000000000000)
    # However, jupyterbook-patches has a patch `mathjax` that must be disabled, as it is not needed anymore
    # This has to occur as early as possible, as patches hooks into config-inited too
    app.connect("config-inited", disable_patch, priority=-10000000000000000000)
    # Ensure Thebe generated math can find KaTeX
    # uses settings from sphinxcontrib.katex from builder-inited
    # so delay a while
    app.connect("builder-inited", _fix_thebe_prerender_combo, priority=10000000000000000000) 
    # Enable sphinxcontrib.katex
    app.setup_extension("sphinxcontrib.katex")
    # create a registry for replacements of templated macros
    app.connect("builder-inited", init_registry, priority=100)
    # Make sure the registry of templated macros is current
    app.connect("env-get-outdated", get_outdated)
    # Copy our own custom KaTeX CSS for TeachBooks
    app.connect("build-finished", copy_custom_assets)
    # Add crossorigin='anonymous' to the KaTeX remote CSS
    app.connect("html-page-context", modify_css_attributes)
    # Add config values
    app.add_config_value("teachbooks_katex", {}, "env")
    # add a replacer function for source code containing math inside \text commands
    app.connect('source-read', replace_text_in_source)
    # replace templated macros
    app.connect("source-read", on_source_read)
    
    return {}

def match_at(text, pos, parts):
    """Match the rest of a template at pos. Return (args, end) or None."""
    args = {}
    for number, literal in zip(parts[1::2], parts[2::2]):
        if not literal:  # undelimited parameter
            start = re.compile(r"\s*").match(text, pos).end()
            pos = take_one(text, start)
            if pos is None:
                return None
            args[number] = strip_braces(text[start:pos])
            continue
        start, depth = pos, 0
        while pos < len(text):
            if depth == 0 and text.startswith(literal, pos):
                break
            if text[pos] == "\\":
                pos += 2  # skip \{, \} and the start of commands
                continue
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth < 0:
                    return None
            pos += 1
        else:
            return None
        args[number] = strip_braces(text[start:pos])
        pos += len(literal)
    return args, pos


def strip_braces(arg):
    """Like TeX, drop braces that enclose the whole argument."""
    if not (arg.startswith("{") and arg.endswith("}")):
        return arg
    depth = 0
    for token in re.finditer(r"\\.|[{}]", arg, re.S):
        depth += {"{": 1, "}": -1}.get(token[0], 0)
        if depth == 0 and token.end() < len(arg):
            return arg  # e.g. {a}+{b}
    return arg[1:-1]


def replace(text, template, replacement):
    parts = re.split(r"#(\d)", template)
    out, done = [], 0
    while (start := text.find(parts[0], done)) != -1:
        head_end = start + len(parts[0])
        # \abc must not match the start of a longer name such as \abcd
        longer_name = re.fullmatch(r"\\[A-Za-z]+", parts[0]) and re.match(
            r"[A-Za-z]", text[head_end:]
        )
        found = None if longer_name else match_at(text, head_end, parts)
        if found is None:  # not a full match: leave it as it is
            out.append(text[done:head_end])
            done = head_end
            continue
        args, end = found
        args = {n: replace(a, template, replacement) for n, a in args.items()}
        out.append(text[done:start])
        out.append(re.sub(r"#(\d)", lambda m: args[m[1]], replacement))
        done = end
    out.append(text[done:])
    return "".join(out)


def register(env, template, replacement):
    env.source_replacements.append((template, replacement))


def init_registry(app):
    env = app.env
    env.source_replacements_old = getattr(env, "source_replacements", [])
    env.source_replacements = []
    for template, replacement in app.teachbooks_templates:
        register(env, template, replacement)


def get_outdated(app, env, added, changed, removed):
    if env.source_replacements != env.source_replacements_old:
        return env.found_docs  # rules changed: re-read everything
    return []


def on_source_read(app, docname, source):
    for template, replacement in app.env.source_replacements:
        source[0] = replace(source[0], template, replacement)

    # also replace {align} with {align*}
    source[0] = tidy_align(add_notag(source[0]))

def take_one(text, pos):
    """End of the next token or {group}, as TeX reads an undelimited argument."""
    token = re.compile(r"\\[A-Za-z]+|\\.|.", re.S)
    depth = 0
    while m := token.match(text, pos):
        depth += {"{": 1, "}": -1}.get(m[0], 0)
        pos = m.end()
        if depth <= 0:
            return pos if depth == 0 else None
    return None

# Order matters: "\\" must be tried before other backslash sequences
TOKEN = re.compile(r"""
      \\\\\*?(?:\[[^\]]*\])?      # row break: \\, \\*, \\[2ex]
    | \\(?:begin|end)\{[^}]*\}    # \begin{...} and \end{...}
    | \\[a-zA-Z]+                 # other commands
    | \\.                         # escaped characters: \%, \{, \}
    | %[^\n]*                     # comments
    | [{}]                        # braces
""", re.VERBOSE)

def add_notag(source):
    insert_at = []          # positions where \notag should go
    in_align = False
    pos = 0

    for m in TOKEN.finditer(source):
        # Plain text between the previous token and this one
        if in_align:
            text = source[pos:m.start()].rstrip()
            if text.strip():
                row_end = pos + len(text)
        pos = m.end()
        tok = m.group()

        if tok.startswith("%"):
            continue

        if not in_align:
            if tok == r"\begin{align}":
                in_align = True
                depth, row_end, numbered_ok = 0, None, False
            continue

        # A row ends at a top-level \\ or at \end{align}
        if depth == 0 and (tok.startswith(r"\\") or tok == r"\end{align}"):
            if row_end is not None and not numbered_ok:
                insert_at.append(row_end)
            row_end, numbered_ok = None, False
            in_align = tok != r"\end{align}"
            continue

        if tok == "{" or tok.startswith(r"\begin{"):
            depth += 1
        elif tok == "}" or tok.startswith(r"\end{"):
            depth -= 1
        elif tok in (r"\notag", r"\nonumber", r"\tag"):
            numbered_ok = True      # leave this row alone
        row_end = m.end()

    if in_align:
        raise ValueError(r"\begin{align} without matching \end{align}")

    # Insert from the back so earlier positions stay valid
    for i in reversed(insert_at):
        source = source[:i] + r" \notag" + source[i:]
    return source

def tidy_align(source):
    def clean(m):
        block = re.sub(r"\n\s*\n", "\n", m.group())            # blank lines
        return re.sub(r"\\\\\s*(?=\\end\{align\})", "", block)  # final \\
    return re.sub(r"\\begin\{align\}.*?\\end\{align\}", clean, source, flags=re.DOTALL)