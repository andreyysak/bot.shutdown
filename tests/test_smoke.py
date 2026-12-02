import bot


def test_main_runs(capsys) -> None:
    bot.main()
    assert "Hello from bot!" in capsys.readouterr().out
