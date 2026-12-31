extends Node3D

var elapsed: float = 0.0

@onready var time_label: Label = $TimeLabel


func _ready() -> void:
	time_label.text = "Time: 0"


func _process(delta: float) -> void:
	elapsed += delta
	time_label.text = "Time: %d" % int(elapsed)
