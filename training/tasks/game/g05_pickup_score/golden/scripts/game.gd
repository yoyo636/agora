extends Node3D

var score: int = 0

@onready var score_label: Label = $UI/ScoreLabel


func _ready() -> void:
	score_label.text = "Score: 0"
	for node in $Coins.get_children():
		var coin: Area3D = node as Area3D
		if coin != null:
			coin.picked_up.connect(_on_coin_picked)


func _on_coin_picked(_coin: Node3D, _body: Node3D) -> void:
	score += 1
	score_label.text = "Score: %d" % score
