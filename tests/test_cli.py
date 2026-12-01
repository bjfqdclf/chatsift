

def test_setup_hooks_command_does_not_clobber_subcommand_name():
    """--command 曾把子命令名覆盖成 None，导致 `sift` 误判为无子命令而打印帮助。"""
    from chatsift.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["setup-hooks", "--dry-run"])
    assert args.command == "setup-hooks"
    assert args.func.__name__ == "cmd_setup_hooks"

    args = parser.parse_args(["setup-hooks", "--command", "/x/sift hook"])
    assert args.hook_command == "/x/sift hook"
    assert args.command == "setup-hooks"
