"""Shared app instance, console, common options and helpers."""

from typing import Annotated, Optional

import typer
from rich.console import Console

THINK_LOGO = r"""
                                  .&&&;
      :$&&&&&&&&&&&:&&&&;  $&&&& &&&&&  :&&&&&  &&&&:&&&&&  $&&&&&
     $$$$&&&&&$$$$+&&&&&   &&&&&;&&&&+$&&&&&&&:.&&&&;&&&&$&&&&&:
         &&&&&    ;&&&&&&&&&&&& &&&&& &&&&+&&&$&&&&:&&&&&&&&&$
        $&&&&     &&&&&   &&&&Xx&&&& &&&&::&&&&&&&&.&&&&x:&&&&&
        &&&&&    $&&&&.  &&&   &&$   &&&&  &&&&&&& &&&&&   &&&&&.
                               &&&&
                              $&&$&
"""

THINK_CAR = r"""
                                      .:x&&&$$$XXx++;: .:;:::;;;;;+++;;+x$$$&&&&&&&&&&&$X;.
                                   .;x$&&$;:;;::: .:;+:.:;++x++xxx;:;+++++::;+++;::+xXX$&&X+:
                                 :++$&&X:;+::..:.::;+x:+xx+;:...::.:. ..:::..:: :::;;.::+&$Xx;.
                              :;+$XXX:..: ::::.:::.;+.xx.:.. :::. .::::::.::..::.;:..:::;+X;+X+:
                            :+$&&X;;;.:.:....:.;;;+;+Xx::;::.::: ...... ..::..::.:::...:::X+:;x+:
                         .:+X$X+;:;::::.::: . .++;:XX;:;:+:..:..  ....:....::.::..::;;;:..+X; ;x+.
                       .;Xx+X+..:.:.::;;:::.::+;:XX+;:::;;..  .. ..  ... .....::....:..;;;:X; .;x;
                  .:+XX+++;;;::.:.. .::::::;x+:;XX;:: :.:. .  .... ..  ....:;::: ... .:;:;:x;. .+x;
             .;+;:x&&x++x::;:. ..:.: ..:.:++.;X+;: :;xX$$$Xx:...  .:.......:.:::+xxXXX+;:+++;   :+x
          .:;+X+++$&X++:;;;;;;;::;+;+;::xX+;x+;..:.X&$$$$&$&X:::;;:;+xxxxxx+;+xXXXXXXXXXxxx+:.....;
        .;+xXX;::;+$x;;.;;+;;;;+;:::;:;X;;XX;...::;Xx;:;;+X++XXXXXxXXxxxxxx++xx+;:.     ..       .
      .:;++xx+:++::x$$X;;;++XXXX:xx+;;;;$&X::::;++;;X$X+;++;:+++++++:...    ..:::...   .....      .
     .:;;::++: :;; .::::+x+;+X$X;X+++;:+;;++++;++;:.;;;::;xx;..     ...  ..:::.....     .         :
    .;;:...;+;;+;;.:::::;;;::;;;;;+;:::;+++;;:::;;:;+xx;..         .....  .: .....  ...  ......  .+
   :;;:.. .::;;:.:::..  ....:::::::...:.:.   . ::;++x+:  ....       ...    .:.     ...::..  ;;;  :+
 .:;;:.. .::::::::::         ...... :... .. .. ....:                            ... .:::.:+xX+Xx+;+
 ;;;:.. .::::.  ::::      .     .. .....:..  . . ...                           .:. :::.+xXXx+;+xXX+
 ;;:..... .. ...:::       .:.   ... ..  . .. . ... .                           ...::.;X$x;: .   ;$$
 ;;.:.:......::::.        . :::.::..... ....   . . .                           ..:..;$x:::;;++: +&$
 :::.::...:;;;;:.  ..   ...:::.:;;:. ..  ..    .  .                            . . ;Xx:;+;;+XXx;&&;
 ..:.:::::::::.     .....    :;;XX$XXXx;..   .                         ..  .     .:xX.;+;;;:::Xx&+
 ..::.::::..  .   ...    :+XXXXx;;+XXXXXXX+: ...                .... .......  ..  ;X:::+:::.:.+X&.
 : .::::::...:;:...   ;+XXXXx+::;;+;;:.;xXXx: . .          ... ... .......::;+xx;;X+. :x;:..:::&+
 ::..::;:::::;:;.  .:+XXx;:::;:::::::::::.;xx:. .    ....  . .     :.;+xxxxXXxxxX$+:. :+;:.;;;$x.
 :;:::.::;;;:;+;:.;+XX+.:::::;;;:;.:+x;:::.:x+.:::.  ..... . :;+xxxxXXxXXXXX;.  ;&&&x::+X+:+$&+.
 + :::::.......:.:XX+:++;.;xX$xX;;x;:;;;:.: +x.:::.. ..:;+xxxxXxxxxXx;.          ;X&&&&&$X$&$;
 x:. ........::..+X:.;+:;+:;:x;$xX++x;++;.:.xx .:+++xxxXxxxxXx;:                   :X&&&&&X:
 ++:  . .. ......x$.:;::xXx:;;;;X+:x+$;$+.:X&$xxXXxxxxx+:
 :x+:.... ...  .;+&;:;.+X+X$X;::;::;;+.$x.X&&$XXx;
  :+++:.:::.. ..+;&x.:;XX+X+.+:::;:::++xx;&&:
   :++X++;+;.::.x+&&:..XX+:+;&X;.:::;.+x:&&;
     .;+XxxXx++xX:x&x  XX:x;xX;x;;:;;x;+&&+
           ;+xX+: :&&$;;XXX$$:;;.:;X+:$&$;
                   ;$&&$:+XX;;;+++x$&&&x:
"""

_HELP_TEXT = (
    "Diagnostic tool for the Ford Think electric vehicle.\n\n"
    "\b\n" + THINK_LOGO + "\n"
    #"\b\n" + THINK_CAR
)

app = typer.Typer(
    name="think-diag",
    help=_HELP_TEXT,
    no_args_is_help=True,
)
console = Console()

# Common options
DbcOption = Annotated[
    Optional[str], typer.Option("--dbc", help="Path to DBC file (default: auto-detect ThinkCAN.dbc)")
]
FilterOption = Annotated[
    Optional[str],
    typer.Option("--filter", help="Comma-separated CAN IDs to show (decimal or 0x hex)"),
]
FilterNameOption = Annotated[
    Optional[str],
    typer.Option("--filter-name", help="Filter messages by name (substring match)"),
]


def format_value(value: object) -> str:
    """Format a signal value for display."""
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return f"{value:.4g}"
    return str(value)
