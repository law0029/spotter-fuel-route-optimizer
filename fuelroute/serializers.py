from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=250)
    destination = serializers.CharField(max_length=250)
    max_range_miles = serializers.FloatField(default=500, min_value=50, max_value=1500)
    mpg = serializers.FloatField(default=10, min_value=1, max_value=100)
    initial_fuel_fraction = serializers.FloatField(default=1, min_value=0.01, max_value=1)
    max_detour_miles = serializers.FloatField(default=15, min_value=0, max_value=100)
